from typing import Literal

from pydantic import BaseModel, Field

JsonScalar = str | int | float | bool | None

SemanticType = Literal[
    "id", "boolean", "datetime", "category", "numeric", "currency", "text", "other"
]


class TopValue(BaseModel):
    value: JsonScalar
    count: int
    pct: float = Field(description="Share of non-null values, from 0 to 100")


class ColumnProfile(BaseModel):
    name: str
    position: int
    dtype: str = Field(description="DuckDB type of the column in the stored Parquet file")
    semantic_type: SemanticType

    non_null_count: int
    null_count: int
    null_pct: float = Field(description="Share of null values, from 0 to 100")
    distinct_count: int | None = None
    distinct_is_approximate: bool = False

    min: int | float | str | None = None
    max: int | float | str | None = None
    mean: float | None = None
    std: float | None = None
    q25: float | None = None
    median: float | None = None
    q75: float | None = None

    # String columns only.
    min_length: int | None = None
    max_length: int | None = None
    avg_length: float | None = None

    top_values: list[TopValue] = Field(default_factory=list)
    sample_values: list[JsonScalar] = Field(default_factory=list)


class DatasetProfile(BaseModel):
    version: int
    row_count: int
    column_count: int
    columns: list[ColumnProfile]
