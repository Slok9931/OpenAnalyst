import time
from pathlib import Path

import duckdb
import pytest

from app.data.query_runner import (
    QueryExecutionError,
    QueryMemoryError,
    QueryTimeoutError,
    run_query,
)
from app.data.sql_validator import validate_sql


@pytest.fixture
def parquet(tmp_path: Path) -> Path:
    path = tmp_path / "it's data.parquet"
    target = str(path).replace("'", "''")
    with duckdb.connect() as connection:
        connection.execute(
            "COPY (SELECT range AS n, DATE '2026-01-01' AS d, 1.5::DECIMAL(4,1) AS price "
            f"FROM range(200000)) TO '{target}' (FORMAT parquet)"
        )
    return path


def test_runs_validated_sql_and_returns_json_values(parquet: Path) -> None:
    columns = {"n": "BIGINT", "d": "DATE", "price": "DECIMAL(4,1)"}
    sql = validate_sql("SELECT n, d, price FROM dataset ORDER BY n", columns, max_rows=2)

    result = run_query(sql, parquet)

    assert [column.name for column in result.columns] == ["n", "d", "price"]
    assert result.rows == [[0, "2026-01-01", 1.5], [1, "2026-01-01", 1.5]]


def test_returns_time_zone_values(parquet: Path) -> None:
    assert isinstance(run_query("SELECT current_timestamp", parquet).rows[0][0], str)


def test_caps_the_rows(parquet: Path) -> None:
    assert len(run_query("SELECT n FROM dataset", parquet, max_rows=3).rows) == 3


def test_stops_a_slow_query(parquet: Path) -> None:
    started = time.monotonic()

    with pytest.raises(QueryTimeoutError):
        run_query(
            "SELECT COUNT(*) FROM dataset a, dataset b WHERE hash(a.n + b.n) = 1",
            parquet,
            timeout_seconds=0.3,
        )

    assert time.monotonic() - started < 5


def test_stops_a_query_that_needs_too_much_memory(
    parquet: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("app.data.query_runner.MEMORY_LIMIT", "20MB")

    with pytest.raises(QueryMemoryError):
        run_query("SELECT repeat(n::VARCHAR, 1000) AS s FROM dataset ORDER BY s", parquet)


@pytest.mark.parametrize(
    "sql",
    [
        "DROP VIEW dataset",
        "SELECT 1; SELECT 2",
        "SET memory_limit = '8GB'",
        "SELECT * FROM read_text('/etc/passwd')",
    ],
)
def test_refuses_what_validation_should_have_caught(parquet: Path, sql: str) -> None:
    with pytest.raises(QueryExecutionError):
        run_query(sql, parquet)


def test_cannot_read_another_dataset(parquet: Path, tmp_path: Path) -> None:
    other = tmp_path / "other.parquet"
    with duckdb.connect() as connection:
        connection.execute(f"COPY (SELECT 1 AS x) TO '{other}' (FORMAT parquet)")

    with pytest.raises(QueryExecutionError):
        run_query(f"SELECT * FROM '{other}'", parquet)
