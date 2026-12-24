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
