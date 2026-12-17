from typing import Literal

from pydantic import BaseModel, Field

from app.schemas.profile import JsonScalar, SemanticType

SummaryDetailLevel = Literal["full", "compact", "minimal"]


class ColumnSummary(BaseModel):
    name: str
    dtype: str
    semantic_type: SemanticType
    description: str | None = None
    null_pct: float | None = None
    distinct_count: int | None = None
    distinct_is_approximate: bool | None = None
    min: int | float | str | None = None
    max: int | float | str | None = None
    mean: float | None = None
    enum_values: list[JsonScalar] | None = None
    sample_values: list[JsonScalar] | None = None
    warnings: list[str] | None = None


class SchemaSummary(BaseModel):
    version: int = 1
    table_name: str
    row_count: int
    column_count: int
    included_column_count: int
    detail_level: SummaryDetailLevel = "full"
    truncated: bool = False
    omitted_column_count: int = 0
    omitted_columns: list[str] = Field(default_factory=list)
    duplicate_row_count: int | None = None
    duplicate_row_pct: float | None = None
    metrics: dict[str, str] = Field(default_factory=dict)
    columns: list[ColumnSummary] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
