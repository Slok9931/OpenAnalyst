from datetime import datetime
from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.data.query_runner import QueryResult
from app.data.sql_validator import MAX_SQL_CHARS
from app.data.tables import Tables
from app.data.visualization import ChartKind, Visualization

MAX_ITEMS = 30
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]


class DashboardCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Name


class DashboardLayoutItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    title: Title
    width: int = Field(ge=1, le=2)


class DashboardUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Name | None = None
    items: list[DashboardLayoutItem] | None = Field(
        default=None, max_length=MAX_ITEMS, description="Every item, in its new order"
    )


class DashboardItemCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dataset_id: UUID
    title: Title
    sql: str = Field(min_length=1, max_length=MAX_SQL_CHARS)
    note: str | None = Field(default=None, max_length=5000)
    tables: Tables | None = None


class DashboardItemResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    dataset_id: UUID
    width: int
    title: str
    note: str | None
    sql: str
    result: QueryResult
    chart: Visualization
    error: str | None
    refreshed_at: datetime


class DashboardSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    created_at: datetime
    updated_at: datetime


class DashboardChartPreview(BaseModel):
    title: str
    kind: ChartKind


class DashboardListItem(DashboardSummary):
    item_count: int
    charts: list[DashboardChartPreview] = Field(description="The first few charts, in order")


class DashboardListResponse(BaseModel):
    items: list[DashboardListItem]


class DashboardResponse(DashboardSummary):
    items: list[DashboardItemResponse]
