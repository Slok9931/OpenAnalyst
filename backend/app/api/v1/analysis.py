"""Analyses that are computed without a model."""

from collections.abc import Mapping
from pathlib import Path
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException

from app.api.v1.ask import ServerBusy, check_and_run
from app.api.v1.datasets import AuthenticatedUser, DatabaseSession, owned_dataset_file
from app.api.v1.limits import counts_as_query
from app.data.dataset_checks import build_profile_with_checks
from app.data.file_cache import FileCache
from app.data.forecast import forecast_series
from app.data.insights import find_insights
from app.data.query_runner import QueryExecutionError, QueryResult, read_column_types
from app.data.stat_tests import AnalysisError, find_column, run_test
from app.data.tables import OtherTable
from app.data.timeseries import RunQuery, SeriesError, load_series
from app.data.visualization import column_kind
from app.models import Dataset
from app.schemas.analysis import (
    ForecastRequest,
    ForecastResponse,
    TestRequest,
    TestResponse,
)
from app.schemas.insights import Insight, InsightsResponse

router = APIRouter(prefix="/datasets", tags=["analysis"])


_insights: FileCache[list[Insight]] = FileCache()


def query_runner(path: Path, others: Mapping[str, OtherTable] | None = None) -> RunQuery:
    """Run our own SQL under the same rules as a model's, so users can also run it again."""
    columns = read_column_types(path)

    def run(sql: str) -> QueryResult:
        try:
            return check_and_run(sql, columns, path, others or {})[1]
        except ServerBusy:
            raise HTTPException(503, detail="The server is busy. Try again shortly.") from None

    return run


def _profile(dataset: Dataset, path: Path) -> dict[str, Any]:
    profile = dataset.profile or build_profile_with_checks(path)
    if profile is None:
        raise HTTPException(503, detail="The dataset could not be profiled")
    return profile


@router.get("/{dataset_id}/insights", response_model=InsightsResponse)
def get_insights(
    dataset_id: UUID, db: DatabaseSession, user: AuthenticatedUser
) -> InsightsResponse:
    """Top findings, trends, anomalies and correlations, strongest first."""
    dataset, path = owned_dataset_file(db, dataset_id, user)
    profile = _profile(dataset, path)
    found = _insights.get(path, lambda: find_insights(path, profile, query_runner(path)))
    return InsightsResponse(dataset_id=dataset.id, insights=found)


@router.post(
    "/{dataset_id}/tests", response_model=TestResponse, dependencies=[Depends(counts_as_query)]
)
def compare_columns(
    dataset_id: UUID, body: TestRequest, db: DatabaseSession, user: AuthenticatedUser
) -> TestResponse:
    """Test whether two columns are related. The test is chosen from what they hold."""
    dataset, path = owned_dataset_file(db, dataset_id, user)
    try:
        return run_test(query_runner(path), _profile(dataset, path), body.column_a, body.column_b)
    except AnalysisError as error:
        raise HTTPException(422, detail=str(error)) from None
    except QueryExecutionError:
        raise HTTPException(422, detail="The columns could not be compared") from None


@router.post(
    "/{dataset_id}/forecast",
    response_model=ForecastResponse,
    dependencies=[Depends(counts_as_query)],
)
def forecast(
    dataset_id: UUID, body: ForecastRequest, db: DatabaseSession, user: AuthenticatedUser
) -> ForecastResponse:
    """Forecast a measure, or the number of rows, over time."""
    dataset, path = owned_dataset_file(db, dataset_id, user)
    profile = _profile(dataset, path)
    try:
        day = find_column(profile, body.date_column)
        if not day["dtype"].startswith(("DATE", "TIMESTAMP")):
            raise AnalysisError(
                f'"{body.date_column}" does not hold dates. If it is text, turn it into dates '
                "in the Prepare tab first."
            )
        if body.value_column:
            value = find_column(profile, body.value_column)
            if column_kind("", value["dtype"]) != "number":
                raise AnalysisError(f'"{body.value_column}" is not a number')
        series = load_series(
            query_runner(path), body.date_column, body.value_column, body.aggregate, body.period
        )
        return forecast_series(series, body.horizon)
    except (AnalysisError, SeriesError) as error:
        raise HTTPException(422, detail=str(error)) from None
    except QueryExecutionError:
        raise HTTPException(422, detail="The forecast could not be calculated") from None
