import json
from pathlib import Path
from typing import Any

import duckdb
import pytest

from app.data.query_runner import QueryResult, ResultColumn, run_query
from app.data.visualization import MAX_BARS, visualize


def result(columns: list[tuple[str, str]], rows: list[list[Any]]) -> QueryResult:
    return QueryResult(columns=[ResultColumn(name=n, dtype=t) for n, t in columns], rows=rows)


CITY = ("city", "VARCHAR")
TOTAL = ("total", "DECIMAL(10,2)")


@pytest.mark.parametrize(
    ("columns", "rows", "kind"),
    [
        ([CITY, TOTAL], [["a", 2], ["b", 1]], "bar"),
        ([TOTAL, CITY], [[2, "a"], [1, "b"]], "bar"),
        ([("d", "DATE"), TOTAL], [["2026-02-01", 2], ["2026-01-01", 1]], "line"),
        ([("year", "BIGINT"), TOTAL], [[2026, 2], [2025, 1]], "line"),
        ([("x", "DOUBLE"), ("y", "HUGEINT")], [[1.0, 2], [3.0, 4]], "scatter"),
        ([TOTAL], [[5]], "kpi"),
        ([("year", "BIGINT")], [[2026]], "kpi"),
        ([TOTAL], [[None]], "table"),
        ([TOTAL], [[1], [2]], "table"),
        ([CITY, TOTAL], [], "table"),
        ([CITY, TOTAL], [["a", 1]], "table"),
        ([CITY, TOTAL], [["a", 1], ["a", 2]], "table"),
        ([CITY, ("country", "VARCHAR")], [["a", "b"], ["c", "d"]], "table"),
        ([CITY, TOTAL, ("n", "BIGINT")], [["a", 1, 2], ["b", 1, 2]], "table"),
        ([CITY, ("items", "INTEGER[]")], [["a", [1]], ["b", [2]]], "table"),
    ],
)
def test_chooses_a_chart_from_the_shape(
    columns: list[tuple[str, str]], rows: list[list[Any]], kind: str
) -> None:
    chart = visualize(result(columns, rows))

    assert chart.kind == kind
    json.dumps(chart.model_dump(), allow_nan=False)


def test_bars_are_limited_and_say_so() -> None:
    chart = visualize(result([CITY, TOTAL], [[str(i), i] for i in range(MAX_BARS + 5)]))

    assert chart.option is not None and chart.note is not None
    assert len(chart.option["series"][0]["data"]) == MAX_BARS


def test_line_points_are_in_date_order() -> None:
    rows = [["2026-02-01", 2], [None, 9], ["2026-01-01", 1]]

    chart = visualize(result([("d", "DATE"), TOTAL], rows))

    assert chart.option is not None
    assert chart.option["series"][0]["data"] == [["2026-01-01", 1], ["2026-02-01", 2]]


def test_reads_the_types_duckdb_reports(tmp_path: Path) -> None:
    path = tmp_path / "d.parquet"
    with duckdb.connect() as connection:
        connection.execute(f"COPY (SELECT range AS n FROM range(10)) TO '{path}' (FORMAT parquet)")
    sql = "SELECT (n % 2 = 0) AS even, SUM(n) AS total FROM dataset GROUP BY even"

    chart = visualize(run_query(sql, path))

    assert chart.kind == "bar" and chart.option is not None
    assert sorted(chart.option["yAxis"]["data"]) == ["false", "true"]
