from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints


class MetricInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]
    expression: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=250)
    ]


class MetricResponse(BaseModel):
    id: UUID
    name: str
    expression: str
    columns: list[str]
    problem: str | None = Field(
        default=None, description="Why the metric cannot be used for the dataset that was asked for"
    )


class MetricListResponse(BaseModel):
    items: list[MetricResponse]
