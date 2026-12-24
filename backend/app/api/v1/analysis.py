"""Analyses that are computed without a model."""

from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, HTTPException

from app.api.v1.ask import ServerBusy, run_limited
from app.api.v1.datasets import AuthenticatedUser, DatabaseSession, owned_dataset_file
from app.data.dataset_checks import build_profile_with_checks
from app.data.insights import find_insights
from app.data.query_runner import QueryResult, read_column_types
from app.data.sql_validator import validate_sql
from app.data.timeseries import RunQuery
from app.llm.text_to_sql import TABLE_NAME
from app.schemas.insights import InsightsResponse

router = APIRouter(prefix="/datasets", tags=["analysis"])


def query_runner(path: Path) -> RunQuery:
    """Run our own SQL under the same rules as a model's, so users can also run it again."""
    columns = read_column_types(path)

    def run(sql: str) -> QueryResult:
        try:
            return run_limited(validate_sql(sql, columns, table_name=TABLE_NAME), path)
        except ServerBusy:
            raise HTTPException(503, detail="The server is busy. Try again shortly.") from None

    return run


@router.get("/{dataset_id}/insights", response_model=InsightsResponse)
def get_insights(
    dataset_id: UUID, db: DatabaseSession, user: AuthenticatedUser
) -> InsightsResponse:
    """Top findings, trends, anomalies and correlations, strongest first."""
    dataset, path = owned_dataset_file(db, dataset_id, user)
    profile = dataset.profile or build_profile_with_checks(path)
    if profile is None:
        raise HTTPException(503, detail="The dataset could not be profiled")
    return InsightsResponse(
        dataset_id=dataset.id, insights=find_insights(path, profile, query_runner(path))
    )
