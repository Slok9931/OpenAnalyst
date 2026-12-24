from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.schemas.feedback import FeedbackItem


class ConversationItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    dataset_id: UUID | None
    title: str
    created_at: datetime
    updated_at: datetime


class ConversationListResponse(BaseModel):
    items: list[ConversationItem]
    total: int


class MessageItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    role: str
    content: str
    sql_query: str | None
    result_metadata: dict[str, Any] | None
    feedback: FeedbackItem | None = None
    created_at: datetime


class ConversationDetail(ConversationItem):
    messages: list[MessageItem]
