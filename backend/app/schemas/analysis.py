from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.data.query_runner import QueryResult
from app.data.visualization import Visualization

ColumnName = Field(min_length=1, max_length=1000)


class TestRequest(BaseModel):
    __test__ = False  # Not a pytest class.
    model_config = ConfigDict(extra="forbid")

    column_a: str = ColumnName
    column_b: str = ColumnName


class TestResponse(BaseModel):
    __test__ = False
    test: Literal["welch_t", "anova", "chi_square", "pearson"]
    test_name: str
    question: str
    statistic: float
    p_value: float
    significant: bool
    effect_name: str
    effect_size: float
    effect_label: Literal["negligible", "small", "medium", "large"]
    summary: str
    warnings: list[str]
    sql: str
    result: QueryResult
    chart: Visualization


class ForecastRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    date_column: str = ColumnName
    value_column: str | None = Field(
        default=None, max_length=1000, description="Leave out to forecast the number of rows"
    )
    aggregate: Literal["sum", "avg"] = "sum"
    period: Literal["day", "week", "month", "quarter", "year"] | None = Field(
        default=None, description="Chosen from the range of dates if left out"
    )
    horizon: int = Field(default=6, ge=1, le=60, description="Periods to forecast")


class ForecastPoint(BaseModel):
    date: str
    value: float
    low: float
    high: float


class ForecastResponse(BaseModel):
    label: str
    period: str
    method: str
    history: list[tuple[str, float]]
    forecast: list[ForecastPoint]
    typical_error: float
    summary: str
    notes: list[str]
    sql: str
    chart: Visualization
