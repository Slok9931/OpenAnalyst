from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.llm.text_to_sql import MAX_QUESTION_CHARS
from app.schemas.provider import ProviderSelection


class AskRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(min_length=1, max_length=MAX_QUESTION_CHARS, pattern=r"\S")
    provider: ProviderSelection
    conversation_id: UUID | None = None  # Omit to start a new conversation.
