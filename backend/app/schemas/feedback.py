from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.data.sql_validator import MAX_SQL_CHARS


class FeedbackRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rating: Literal["up", "down"]
    correction: str | None = Field(
        default=None, max_length=MAX_SQL_CHARS, description="SQL that would have been right"
    )
    use_as_example: bool = Field(
        default=False,
        description="Consent to send this question and its SQL to the model with similar questions",
    )


class FeedbackItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    rating: Literal["up", "down"]
    correction: str | None
    use_as_example: bool
