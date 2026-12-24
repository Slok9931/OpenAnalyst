from typing import Any

import pytest

from app.data.facts import describe_result
from app.data.query_runner import QueryResult, ResultColumn

BY_REGION = "SELECT region, SUM(amount) AS total_sales FROM dataset GROUP BY region"


def table(columns: dict[str, str], *rows: list[Any]) -> QueryResult:
    return QueryResult(
        columns=[ResultColumn(name=name, dtype=dtype) for name, dtype in columns.items()],
        rows=list(rows),
    )


def regions(*values: float) -> QueryResult:
    rows = [[name, value] for name, value in zip("ABCDEFGH", values, strict=False)]
    return table({"region": "VARCHAR", "total_sales": "DOUBLE"}, *rows)


def test_groups_get_highest_lowest_total_and_shares() -> None:
    assert describe_result(regions(500.0, 200.5, 100, 100, 60, 39.5), BY_REGION) == [
        "Highest total sales: 500 (A)",
        "Lowest total sales: 39.5 (F)",
        "Total total sales: 1,000",
        "Share of the highest total sales in the total: 50.0%",
        "Share of the 3 highest total sales in the total: 80.0%",
    ]


def test_dates_get_the_change_over_time_whatever_the_order() -> None:
    result = table(
        {"month": "DATE", "orders": "BIGINT"},
        ["2026-03-01", 150],
        ["2026-01-01", 100],
        ["2026-02-01", 200],
    )
    sql = "SELECT month, COUNT(*) AS orders FROM dataset GROUP BY month"

    assert describe_result(result, sql) == [
        "Highest orders: 200 (February 2026)",
        "Lowest orders: 100 (January 2026)",
        "orders from January 2026 to March 2026: 100 to 150, up 50 (50.0%)",
        "orders from February 2026 to March 2026: 200 to 150, down 50 (25.0%)",
        "Total orders: 450",
    ]


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT region, AVG(amount) AS total_sales FROM dataset GROUP BY region",
        "SELECT region, COUNT(DISTINCT id) AS total_sales FROM dataset GROUP BY region",
        "SELECT region, SUM(a) / SUM(b) AS total_sales FROM dataset GROUP BY region",
        "SELECT region, amount AS total_sales FROM dataset",
        f"{BY_REGION} LIMIT 3",
        f"{BY_REGION} HAVING SUM(amount) > 1",
        "SELECT region, SUM(amount) AS total_sales FROM dataset GROUP BY ROLLUP (region)",
        "SELECT region, SUM(amount) OVER () AS total_sales FROM dataset GROUP BY region",
        "not sql (",
    ],
)
def test_no_total_when_the_rows_do_not_add_up_to_everything(sql: str) -> None:
    facts = describe_result(regions(3, 2, 1), sql)

    assert facts == ["Highest total sales: 3 (A)", "Lowest total sales: 1 (C)"]


@pytest.mark.parametrize(
    ("measure", "expected"),
    [
        ("ROUND(SUM(amount), 0)", "about 787,640"),
        ("SUM(amount)::INT", "about 787,640"),
        ("ROUND(COALESCE(SUM(amount), 0), 2)", "about 787,636"),
        ("SUM(amount)::DOUBLE", "787,636"),
        ("ROUND(SUM(amount), -4)", None),
        ("ROUND(AVG(amount), 0)", None),
    ],
)
def test_a_total_of_rounded_groups_is_not_shown_as_exact(
    measure: str, expected: str | None
) -> None:
    sql = f"SELECT region, {measure} AS total_sales FROM dataset GROUP BY region"
    facts = describe_result(regions(252447, 201000, 175854, 158335), sql)

    totals = [fact for fact in facts if fact.startswith("Total")]
    assert totals == ([f"Total total sales: {expected}"] if expected else [])


def test_a_limit_that_cut_nothing_keeps_the_total() -> None:
    assert "Total total sales: 6" in describe_result(regions(3, 2, 1), f"{BY_REGION} LIMIT 1000")


def test_awkward_values() -> None:
    assert describe_result(regions(5, 5, 1), BY_REGION)[0].endswith("5 (shared by 2 rows)")
    assert describe_result(regions(5, 5), BY_REGION)[0] == "total sales: 5 in every row"
    assert describe_result(regions(5), BY_REGION) == []
    # No share of a total that has negative parts, and no percentage from zero.
    assert not any("Share" in fact for fact in describe_result(regions(5, -5), BY_REGION))
    years = table({"order_year": "BIGINT", "n": "BIGINT"}, [2024, 0], [2025, 1200], [None, None])
    assert describe_result(years, "SELECT 1")[:2] == [
        "Highest n: 1,200 (2025)",
        "Lowest n: 0 (2024)",
    ]
    years.rows.pop()
    assert describe_result(years, "SELECT 1")[2] == "n from 2024 to 2025: 0 to 1,200, up 1,200"


def test_ids_and_results_without_labels_have_no_facts() -> None:
    ids = table({"name": "VARCHAR", "customer_id": "BIGINT"}, ["a", 1], ["b", 2])
    pairs = table({"price": "DOUBLE", "size": "DOUBLE"}, [1.0, 2.0], [2.0, 3.0])

    assert describe_result(ids, "SELECT 1") == describe_result(pairs, "SELECT 1") == []
