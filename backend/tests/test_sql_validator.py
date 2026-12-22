import duckdb
import pytest

from app.data.sql_validator import SQLValidationError, validate_sql

COLUMNS = {"region": "VARCHAR", "amount": "DOUBLE", "sold on": "DATE"}


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT * FROM dataset",
        "SELECT region, SUM(amount) AS total FROM dataset GROUP BY region ORDER BY total DESC",
        "SELECT date_trunc('month', \"sold on\") AS m, COUNT(*) FROM dataset GROUP BY m",
        "WITH t AS (SELECT region, AVG(amount) AS a FROM dataset GROUP BY region) SELECT * FROM t",
        "SELECT region FROM dataset WHERE amount > (SELECT MEDIAN(amount) FROM dataset)",
        "SELECT region FROM dataset UNION SELECT region FROM dataset",
        "SELECT CASE WHEN amount > 1 AND amount < 5 THEN 'mid' END AS band FROM dataset",
        "SELECT ROUND(amount, 1), RANK() OVER (ORDER BY amount) FROM dataset",
    ],
)
def test_accepts_analytical_queries_and_they_run(sql: str) -> None:
    safe = validate_sql(sql, COLUMNS)

    with duckdb.connect() as connection:
        connection.execute('CREATE TABLE dataset (region VARCHAR, amount DOUBLE, "sold on" DATE)')
        connection.execute(safe).fetchall()


def test_width_bucket_is_rewritten_for_duckdb_and_preserves_bucket_edges() -> None:
    safe = validate_sql("SELECT WIDTH_BUCKET(amount, 0, 100, 5) AS bucket FROM dataset", COLUMNS)

    with duckdb.connect() as connection:
        connection.execute('CREATE TABLE dataset (region VARCHAR, amount DOUBLE, "sold on" DATE)')
        connection.execute(
            "INSERT INTO dataset VALUES ('low', -1, NULL), ('a', 1, NULL), ('b', 20, NULL), "
            "('c', 99, NULL), ('high', 100, NULL), ('null', NULL, NULL)"
        )
        assert [row[0] for row in connection.execute(safe).fetchall()] == [0, 1, 2, 5, 6, None]


@pytest.mark.parametrize(
    "sql",
    [
        "",
        "DROP TABLE dataset",
        "DELETE FROM dataset",
        "SELECT 1; DROP TABLE dataset",
        "COPY dataset TO 'out.csv'",
        "ATTACH 'x.db'",
        "PRAGMA database_list",
        "SET memory_limit = '10GB'",
        "SELECT * INTO copy FROM dataset",
        "WITH d AS (DELETE FROM dataset RETURNING *) SELECT * FROM d",
        "SELECT * FROM read_csv('/etc/passwd')",
        "SELECT * FROM '/etc/passwd'",
        "SELECT * FROM glob('*')",
        "SELECT * FROM range(1000000000)",
        "SELECT read_text('/etc/passwd') FROM dataset",
        "SELECT getenv('HOME') FROM dataset",
        "SELECT repeat('x', 1000000000) FROM dataset",
        "SELECT * FROM information_schema.tables",
        "SELECT * FROM duckdb_settings",
        "SELECT * FROM dataset, (WITH duckdb_settings AS (SELECT 1) SELECT 1), duckdb_settings",
        "WITH a AS (SELECT * FROM duckdb_settings), duckdb_settings AS (SELECT 1) SELECT * FROM a",
        "WITH RECURSIVE t AS (SELECT 1 UNION ALL SELECT * FROM t) SELECT * FROM t",
        "SELECT missing FROM dataset",
        'SELECT "Regoin" FROM dataset',
        "SELECT SUM(region) FROM dataset",
    ],
)
def test_rejects_unsafe_or_invalid_queries(sql: str) -> None:
    with pytest.raises(SQLValidationError):
        validate_sql(sql, COLUMNS)


@pytest.mark.parametrize(
    ("sql", "ending"),
    [
        ("SELECT * FROM dataset", "LIMIT 100"),
        ("SELECT * FROM dataset LIMIT 5", "LIMIT 5"),
        ("SELECT * FROM dataset LIMIT 5000", "LIMIT 100"),
        ("SELECT * FROM dataset LIMIT 50%", "LIMIT 100"),
        ("SELECT * FROM dataset LIMIT 50 + 500", "LIMIT 100"),
    ],
)
def test_enforces_the_row_limit(sql: str, ending: str) -> None:
    assert validate_sql(sql, COLUMNS, max_rows=100).endswith(ending)
