from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

Operation = Literal[
    "trim_text",
    "placeholders_to_missing",
    "merge_spellings",
    "convert_to_number",
    "convert_to_date",
    "drop_column",
    "drop_duplicates",
    "drop_missing",
    "fill_missing",
]
DateFormat = Literal[
    "%Y-%m-%d",
    "%Y/%m/%d",
    "%d/%m/%Y",
    "%m/%d/%Y",
    "%d-%m-%Y",
    "%m-%d-%Y",
    "%d.%m.%Y",
    "%d %b %Y",
    "%d %B %Y",
    "%b %d, %Y",
    "%B %d, %Y",
    "%Y-%m-%d %H:%M:%S",
    "%d/%m/%Y %H:%M",
    "%m/%d/%Y %H:%M",
]


class CleaningStep(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    operation: Operation
    column: str | None = Field(default=None, max_length=1000)
    # For fill_missing.
    method: Literal["mean", "median", "mode", "value"] | None = None
    value: str | None = Field(default=None, max_length=1000)
    # For convert_to_date.
    date_format: DateFormat | None = None
    # More ways the same column writes dates. Each value is read by the first format that fits.
    other_formats: tuple[DateFormat, ...] = Field(default=(), max_length=10)

    @model_validator(mode="after")
    def check_options(self) -> "CleaningStep":
        if (self.column is None) != (self.operation == "drop_duplicates"):
            raise ValueError("Every step except drop_duplicates needs a column")
        if (self.method is not None) != (self.operation == "fill_missing"):
            raise ValueError("Only fill_missing needs a method")
        if (self.value is not None) != (self.method == "value"):
            raise ValueError('Only the method "value" needs a value')
        if (self.date_format is not None) != (self.operation == "convert_to_date"):
            raise ValueError("Only convert_to_date needs a date format")
        if self.other_formats:
            if self.date_format is None:
                raise ValueError("Only convert_to_date can have other formats")
            # 03/04/2024 would be read by whichever came first, which hides a wrong guess.
            shapes = [
                shape.replace("%d", "%m").replace("%B", "%b")
                for shape in (self.date_format, *self.other_formats)
            ]
            if len(set(shapes)) < len(shapes):
                raise ValueError("Two of the date formats would read the same values")
        return self


class CleaningSuggestion(BaseModel):
    step: CleaningStep
    title: str
    detail: str
    affected: int
    recommended: bool = Field(description="Safe enough to be selected by default")


class CleaningLogEntry(BaseModel):
    id: UUID
    step: CleaningStep
    title: str
    affected: int
    applied_at: datetime


class CleaningRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    steps: list[CleaningStep] = Field(min_length=1, max_length=100)


class CleaningResponse(BaseModel):
    dataset_id: UUID
    row_count: int
    column_count: int
    suggestions: list[CleaningSuggestion]
    log: list[CleaningLogEntry]
