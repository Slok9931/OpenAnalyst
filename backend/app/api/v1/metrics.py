"""Business terms with their formulas, shared by all datasets of a user."""

from collections.abc import Mapping
from uuid import UUID

from fastapi import APIRouter, HTTPException, Response, status
from sqlalchemy.exc import IntegrityError

from app.api.v1.datasets import AuthenticatedUser, DatabaseSession, owned_dataset_file
from app.data.metrics import (
    MAX_METRICS,
    MetricError,
    clean_expression,
    columns_of,
    fit_to,
    list_metrics,
)
from app.data.query_runner import read_column_types
from app.models import Metric
from app.schemas.metric import MetricInput, MetricListResponse, MetricResponse

router = APIRouter(prefix="/metrics", tags=["metrics"])


def _response(metric: Metric, columns: Mapping[str, str] | None = None) -> MetricResponse:
    problem = None
    if columns is not None:
        try:
            fit_to(metric.expression, columns)
        except MetricError as error:
            problem = str(error)
    return MetricResponse(
        id=metric.id,
        name=metric.name,
        expression=metric.expression,
        columns=columns_of(metric.expression),
        problem=problem,
    )


def _save(db: DatabaseSession, metric: Metric, body: MetricInput) -> MetricResponse:
    try:
        metric.expression = clean_expression(body.expression)
    except MetricError as error:
        raise HTTPException(422, detail=str(error)) from None
    metric.name, metric.name_key = body.name, body.name.lower()
    db.add(metric)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(409, detail="You already have a metric with this name") from None
    return _response(metric)


def _owned(db: DatabaseSession, metric_id: UUID, user: AuthenticatedUser) -> Metric:
    metric = db.get(Metric, metric_id)
    if metric is None or metric.owner_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Metric not found")
    return metric


@router.get("", response_model=MetricListResponse)
def get_metrics(
    db: DatabaseSession, user: AuthenticatedUser, dataset_id: UUID | None = None
) -> MetricListResponse:
    """All metrics. With a dataset, `problem` says which ones it cannot use and why."""
    columns = None
    if dataset_id is not None:
        columns = read_column_types(owned_dataset_file(db, dataset_id, user)[1])
    return MetricListResponse(items=[_response(m, columns) for m in list_metrics(db, user.id)])


@router.post("", response_model=MetricResponse, status_code=status.HTTP_201_CREATED)
def create_metric(
    body: MetricInput, db: DatabaseSession, user: AuthenticatedUser
) -> MetricResponse:
    if len(list_metrics(db, user.id)) >= MAX_METRICS:
        raise HTTPException(409, detail=f"You can have at most {MAX_METRICS} metrics")
    return _save(db, Metric(owner_id=user.id), body)


@router.put("/{metric_id}", response_model=MetricResponse)
def update_metric(
    metric_id: UUID, body: MetricInput, db: DatabaseSession, user: AuthenticatedUser
) -> MetricResponse:
    return _save(db, _owned(db, metric_id, user), body)


@router.delete("/{metric_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_metric(metric_id: UUID, db: DatabaseSession, user: AuthenticatedUser) -> Response:
    db.delete(_owned(db, metric_id, user))
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
