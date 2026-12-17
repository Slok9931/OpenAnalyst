from pydantic import BaseModel, Field

from app.schemas.profile import JsonScalar


class ConstantColumn(BaseModel):
    name: str
    value: JsonScalar


class HighCardinalityColumn(BaseModel):
    name: str
    distinct_count: int
    distinct_pct: float = Field(description="Distinct values as a share of non-null values")


class OutlierColumn(BaseModel):
    name: str
    lower_fence: float
    upper_fence: float
    low_count: int
    high_count: int
    outlier_count: int
    outlier_pct: float = Field(description="Outliers as a share of non-null values")


class MixedTypeColumn(BaseModel):
    name: str
    numeric_count: int
    non_numeric_count: int
    numeric_pct: float
    examples: list[str] = Field(description="Sample values from the minority kind")


class DatasetChecks(BaseModel):
    version: int
    row_count: int
    column_count: int
    duplicate_row_count: int | None = None
    duplicate_row_pct: float | None = None
    empty_columns: list[str] = Field(default_factory=list)
    constant_columns: list[ConstantColumn] = Field(default_factory=list)
    high_cardinality_columns: list[HighCardinalityColumn] = Field(default_factory=list)
    outlier_columns: list[OutlierColumn] = Field(default_factory=list)
    mixed_type_columns: list[MixedTypeColumn] = Field(default_factory=list)
