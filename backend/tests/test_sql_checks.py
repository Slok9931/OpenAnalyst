import pytest

from app.data.sql_validator import SQLValidationError, validate_sql

COLUMNS = {"avg_rating": "DOUBLE", "City": "VARCHAR", "sold": "DATE", "price": "VARCHAR"}


@pytest.mark.parametrize(
    ("sql", "message"),
    [
        ("SELECT average_rating FROM dataset", 'Did you mean "avg_rating"'),
        ("SELECT citty FROM dataset", 'Did you mean "City"'),
        ("SELECT zzz FROM dataset", 'Column "zzz" does not exist.'),
        ("SELECT SUM(price) FROM dataset", "TRY_CAST"),
        ("SELECT * FROM dataset WHERE avg_rating > 'high'", "cannot be compared"),
        ("SELECT * FROM dataset WHERE sold = 'last week'", "cannot be compared"),
        ("SELECT * FROM dataset WHERE sold BETWEEN '2026-01-01' AND 'now-ish'", "now-ish"),
        ("SELECT * FROM dataset WHERE City IN ('a', 5)", "is text"),
        ("SELECT * FROM dataset WHERE 10 < price", "is text"),
    ],
)
def test_explains_the_mistake(sql: str, message: str) -> None:
    with pytest.raises(SQLValidationError, match=message):
        validate_sql(sql, COLUMNS)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM dataset WHERE avg_rating >= '4.5' AND sold > '2026-1-5'",
        "SELECT * FROM dataset WHERE City = 'Patna' AND TRY_CAST(price AS DOUBLE) > 10",
        "SELECT COUNT(*) AS price FROM dataset GROUP BY City HAVING price > 1",
        "WITH t(sold) AS (SELECT City FROM dataset) SELECT * FROM t WHERE sold = 'x'",
    ],
)
def test_allows_valid_comparisons(sql: str) -> None:
    validate_sql(sql, COLUMNS)
