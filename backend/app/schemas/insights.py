from typing import Literal
from uuid import UUID

from pydantic import BaseModel

from app.data.query_runner import QueryResult
from app.data.visualization import Visualization


class Insight(BaseModel):
    kind: Literal["finding", "trend", "anomaly", "correlation", "quality", "overview"]
    title: str
    detail: str
    sql: str
    result: QueryResult
    chart: Visualization


class InsightsResponse(BaseModel):
    dataset_id: UUID
    insights: list[Insight]
