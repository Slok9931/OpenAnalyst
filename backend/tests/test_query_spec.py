import asyncio
from pathlib import Path
from typing import Any, cast

import duckdb
import pytest

from app.data.query_runner import run_query
from app.data.sql_validator import validate_sql
from app.llm.client import LLMClient
from app.llm.query_spec import QuerySpec, compile_spec
from app.llm.strategy import Strategy
from app.llm.text_to_sql import SQLGenerationError, generate_sql
from app.llm.types import CompletionRequest, CompletionResponse, LLMConfig

COLUMNS = {"Region": "VARCHAR", "day": "DATE", "amount": "BIGINT", "paid": "BOOLEAN"}


@pytest.fixture(scope="module")
def parquet(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("spec") / "data.parquet"
    duckdb.execute(
        "COPY (SELECT * FROM (VALUES ('north', DATE '2024-12-31', 10::BIGINT, true),"
        "('south', DATE '2025-01-05', 30::BIGINT, false),"
        "('O''Hare', DATE '2025-01-09', NULL::BIGINT, true),"
        "('north', DATE '2025-02-01', 5::BIGINT, true)) t(\"Region\", day, amount, paid)) "
        f"TO '{path}' (FORMAT PARQUET)"
    )
    return path


def form(**parts: Any) -> QuerySpec:
    empty: dict[str, Any] = {
        "fits": True,
        "columns": [],
        "filters": [],
        "group_by": [],
        "aggregates": [],
        "order": [],
        "limit": None,
    }
    return QuerySpec.model_validate(empty | parts)


def where(column: str, op: str, *values: str) -> dict[str, Any]:
    return {"column": column, "op": op, "values": list(values)}


COUNT = {"function": "count", "column": "*"}


@pytest.mark.parametrize(
    ("parts", "rows"),
    [
        ({"aggregates": [COUNT], "filters": [where("region", "=", "O'Hare")]}, [[1]]),
        ({"aggregates": [COUNT], "filters": [where("amount", ">", "5")]}, [[2]]),
        ({"aggregates": [COUNT], "filters": [where("day", ">=", "2025-01-01")]}, [[3]]),
        ({"aggregates": [COUNT], "filters": [where("paid", "=", "true")]}, [[3]]),
        ({"aggregates": [COUNT], "filters": [where("Region", "in", "north", "south")]}, [[3]]),
        ({"aggregates": [COUNT], "filters": [where("Region", "contains", "NOR")]}, [[2]]),
        ({"columns": ["Region"], "filters": [where("amount", "is_null")]}, [["O'Hare"]]),
        (
            {
                "group_by": [{"column": "Region", "bucket": "none"}],
                "aggregates": [{"function": "sum", "column": "amount"}],
                "order": [{"by": "1", "descending": True}],
                "limit": 2,
            },
            [["south", 30], ["north", 15]],
        ),
        ({"aggregates": [{"function": "avg", "column": "amount", "decimals": 1}]}, [[15.0]]),
        (
            {
                "group_by": [{"column": "day", "bucket": "month"}],
                "aggregates": [COUNT],
                "order": [{"by": "day", "descending": False}],
            },
            [["2024-12-01", 1], ["2025-01-01", 2], ["2025-02-01", 1]],
        ),
        (
            {
                "group_by": [{"column": "day", "bucket": "year"}],
                "aggregates": [{"function": "count_distinct", "column": "Region"}],
                "order": [{"by": "day", "descending": True}],
            },
            [[2025, 3], [2024, 1]],
        ),
    ],
)
def test_compiles_to_sql_that_runs(parts: dict[str, Any], rows: list, parquet: Path) -> None:
    sql = validate_sql(compile_spec(form(**parts), COLUMNS), COLUMNS)

    assert run_query(sql, parquet).rows == rows


@pytest.mark.parametrize(
    ("parts", "message"),
    [
        ({}, "selects nothing"),
        ({"columns": ["regoin"]}, 'Did you mean "Region"'),
        ({"aggregates": [{"function": "sum", "column": "*"}]}, "needs a column"),
        ({"columns": ["day"], "filters": [where("day", "=")]}, "no value"),
        ({"columns": ["day"], "filters": [where("day", ">", "a", "b")]}, "one value"),
        ({"columns": ["day"], "filters": [where("paid", "=", "maybe")]}, "true or false"),
        ({"columns": ["day"], "limit": 0}, "at least 1"),
    ],
)
def test_explains_a_form_that_cannot_work(parts: dict[str, Any], message: str) -> None:
    with pytest.raises(SQLGenerationError, match=message):
        compile_spec(form(**parts), COLUMNS)


def test_values_cannot_break_out_of_the_query() -> None:
    evil = "x' OR 1=1; DROP TABLE dataset --"

    sql = compile_spec(form(columns=["day"], filters=[where("Region", "=", evil)]), COLUMNS)

    assert validate_sql(sql, COLUMNS).count("DROP TABLE") == 1
    assert "x'' OR 1=1" in sql


class ScriptedClient:
    def __init__(self, *replies: str) -> None:
        self.replies = list(replies)
        self.requests: list[CompletionRequest] = []

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        self.requests.append(request)
        return CompletionResponse(content=self.replies.pop(0), model="m", finish_reason="stop")


def generate(client: ScriptedClient) -> str | None:
    result = asyncio.run(
        generate_sql(
            cast(LLMClient, client),
            LLMConfig(model="m"),
            schema_text="Table: dataset",
            question="How many rows?",
            strategy=Strategy(mode="spec"),
            columns=COLUMNS,
        )
    )
    return result.sql


def test_the_model_fills_in_the_form_and_code_writes_the_sql() -> None:
    client = ScriptedClient(form(aggregates=[COUNT]).model_dump_json())

    assert generate(client) == 'SELECT COUNT(*) AS "count" FROM dataset'
    assert client.requests[0].reply_schema is QuerySpec


def test_a_question_the_form_cannot_express_falls_back_to_sql() -> None:
    client = ScriptedClient(form(fits=False).model_dump_json(), "```sql\nSELECT 1\n```")

    assert generate(client) == "SELECT 1"
    assert len(client.requests) == 2
