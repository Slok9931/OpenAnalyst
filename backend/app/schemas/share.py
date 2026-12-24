from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.data.query_runner import QueryResult
from app.data.visualization import Visualization


class ShareCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expires_in_days: int = Field(default=7, ge=1, le=365)


class ShareItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    created_at: datetime
    expires_at: datetime


class ShareCreated(ShareItem):
    token: str = Field(description="Shown only once. The server keeps a hash of it.")


class ShareListResponse(BaseModel):
    items: list[ShareItem]


class SharedItem(BaseModel):
    """What a visitor sees of a chart. No SQL, and no ids of the owner's data."""

    model_config = ConfigDict(from_attributes=True)

    width: int
    title: str
    note: str | None
    result: QueryResult
    chart: Visualization
    refreshed_at: datetime


class SharedDashboard(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    name: str
    items: list[SharedItem]
    expires_at: datetime
