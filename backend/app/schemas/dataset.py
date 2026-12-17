from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field, field_validator

MAX_COLUMN_DESCRIPTION_LENGTH = 1000
MAX_METRIC_NAME_LENGTH = 100
MAX_METRIC_DEFINITION_LENGTH = 500


class DatasetUploadResponse(BaseModel):
    id: UUID
    name: str
    original_filename: str
    file_format: str
    file_size_bytes: int
    row_count: int
    column_count: int
    created_at: datetime


class DatasetSummaryItem(BaseModel):
    id: UUID
    name: str
    original_filename: str
    file_format: str
    file_size_bytes: int
    row_count: int
    column_count: int
    has_profile: bool
    created_at: datetime
    updated_at: datetime


class DatasetListResponse(BaseModel):
    items: list[DatasetSummaryItem]
    total: int
    limit: int
    offset: int


class DatasetColumnsUpdateRequest(BaseModel):
    descriptions: dict[str, str | None] | None = Field(
        default=None,
        description="Map of column name to description; null or empty string removes it.",
    )
    metrics: dict[str, str | None] | None = Field(
        default=None,
        description="Map of metric name to definition; null or empty string removes it.",
    )

    @field_validator("descriptions")
    @classmethod
    def validate_descriptions(
        cls, value: dict[str, str | None] | None
    ) -> dict[str, str | None] | None:
        if value is None:
            return None
        cleaned: dict[str, str | None] = {}
        for column_name, description in value.items():
            if not column_name:
                raise ValueError("Column name cannot be empty")
            if description is None:
                cleaned[column_name] = None
                continue
            trimmed = description.strip()
            if not trimmed:
                cleaned[column_name] = None
                continue
            if len(trimmed) > MAX_COLUMN_DESCRIPTION_LENGTH:
                raise ValueError(
                    f"Description for '{column_name}' exceeds {MAX_COLUMN_DESCRIPTION_LENGTH} characters"
                )
            cleaned[column_name] = trimmed
        return cleaned

    @field_validator("metrics")
    @classmethod
    def validate_metrics(cls, value: dict[str, str | None] | None) -> dict[str, str | None] | None:
        if value is None:
            return None
        cleaned: dict[str, str | None] = {}
        for raw_name, definition in value.items():
            metric_name = raw_name.strip()
            if not metric_name:
                raise ValueError("Metric name cannot be empty")
            if len(metric_name) > MAX_METRIC_NAME_LENGTH:
                raise ValueError(
                    f"Metric name '{metric_name}' exceeds {MAX_METRIC_NAME_LENGTH} characters"
                )
            if metric_name in cleaned:
                raise ValueError(f"Duplicate metric name '{metric_name}'")
            if definition is None:
                cleaned[metric_name] = None
                continue
            trimmed = definition.strip()
            if not trimmed:
                cleaned[metric_name] = None
                continue
            if len(trimmed) > MAX_METRIC_DEFINITION_LENGTH:
                raise ValueError(
                    f"Definition for metric '{metric_name}' exceeds {MAX_METRIC_DEFINITION_LENGTH} characters"
                )
            cleaned[metric_name] = trimmed
        return cleaned


class DatasetColumnsResponse(BaseModel):
    dataset_id: UUID
    descriptions: dict[str, str]
    metrics: dict[str, str]
    updated_at: datetime
