from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class PrivacyColumn(BaseModel):
    name: str
    suggested: Literal["PERSON", "EMAIL", "PHONE", "VALUE"] | None = Field(
        description="What the column seems to hold, if it looks personal"
    )
    masked: bool


class PrivacyResponse(BaseModel):
    enabled: bool
    columns: list[PrivacyColumn]


class PrivacyUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool
    columns: list[str] = Field(default=[], max_length=2000)
