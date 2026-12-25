"""Run validated SQL against dataset files, with limits.

Each query gets its own in-memory DuckDB that can read only those files. Pass SQL that
`validate_sql` returned; these limits are a second line of defence, not a replacement.
This call blocks, so call it from a worker thread.
"""

import threading
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import duckdb
from pydantic import BaseModel

from app.data.json_values import json_value

DEFAULT_TIMEOUT_SECONDS = 10.0
DEFAULT_MAX_ROWS = 1000
MEMORY_LIMIT = "512MB"
THREADS = 2
# Long texts in many rows would fill the memory of the server and of the browser.
MAX_RESULT_CHARS = 20_000_000
FETCH_ROWS = 100


class QueryExecutionError(Exception):
    """The query failed while running."""


class QueryTimeoutError(QueryExecutionError):
    pass


class QueryMemoryError(QueryExecutionError):
    pass


class ResultColumn(BaseModel):
    name: str
    dtype: str


class QueryResult(BaseModel):
    columns: list[ResultColumn]
    rows: list[list[Any]]


def _literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


@contextmanager
def _sandbox(tables: Mapping[str, Path]) -> Iterator[duckdb.DuckDBPyConnection]:
    paths = {name: _literal(str(path.resolve())) for name, path in tables.items()}
    config: dict[str, str | bool | int | float | list[str]] = {
        "memory_limit": MEMORY_LIMIT,
        "threads": THREADS,
        "max_temp_directory_size": "0B",
    }
    with duckdb.connect(config=config) as connection:
        connection.execute(f"SET allowed_paths = [{', '.join(paths.values())}]")
        connection.execute("SET enable_external_access = false")
        for name, path in paths.items():
            table = '"' + name.replace('"', '""') + '"'
            connection.execute(f"CREATE VIEW {table} AS SELECT * FROM read_parquet({path})")
        connection.execute("SET lock_configuration = true")
        yield connection


@contextmanager
def _deadline(connection: duckdb.DuckDBPyConnection, seconds: float) -> Iterator[threading.Event]:
    """Interrupt the connection after `seconds`. The event is set if that happened."""
    done, expired = threading.Event(), threading.Event()

    def watch() -> None:
        if done.wait(seconds):
            return
        expired.set()
        while not done.is_set():
            connection.interrupt()
            done.wait(0.05)

    watcher = threading.Thread(target=watch, daemon=True)
    watcher.start()
    try:
        yield expired
    finally:
        done.set()
        watcher.join()


def _fetch(cursor: duckdb.DuckDBPyConnection, max_rows: int) -> list[tuple[Any, ...]]:
    rows: list[tuple[Any, ...]] = []
    size = 0
    while batch := cursor.fetchmany(min(FETCH_ROWS, max_rows - len(rows))):
        rows += batch
        size += sum(
            len(value) if isinstance(value, str | bytes) else len(str(value))
            for row in batch
            for value in row
            if isinstance(value, str | bytes | list | dict)
        )
        if size > MAX_RESULT_CHARS:
            raise QueryMemoryError("The result is too large. Ask for fewer columns or rows")
        if len(rows) >= max_rows:
            break
    return rows


def run_query(
    sql: str,
    parquet_path: Path,
    *,
    table_name: str = "dataset",
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
    max_rows: int = DEFAULT_MAX_ROWS,
    others: Mapping[str, Path] | None = None,
) -> QueryResult:
    with (
        _sandbox({table_name: parquet_path, **(others or {})}) as connection,
        _deadline(connection, timeout_seconds) as expired,
    ):
        try:
            statements = connection.extract_statements(sql)
            if len(statements) != 1 or statements[0].type != duckdb.StatementType.SELECT:
                raise QueryExecutionError("Only a single SELECT query can run")
            cursor = connection.execute(statements[0])
            columns = [
                ResultColumn(name=str(item[0]), dtype=str(item[1]))
                for item in cursor.description or []
            ]
            rows = _fetch(cursor, max_rows)
        except duckdb.Error as error:
            if expired.is_set():
                raise QueryTimeoutError(
                    f"The query took longer than {timeout_seconds:g} seconds"
                ) from error
            if isinstance(error, duckdb.OutOfMemoryException):
                raise QueryMemoryError("The query needs too much memory") from error
            raise QueryExecutionError(str(error)) from error
    return QueryResult(columns=columns, rows=[[json_value(v) for v in row] for row in rows])


def read_column_types(parquet_path: Path) -> dict[str, str]:
    """Each column of the file with its DuckDB type, as `validate_sql` needs it."""
    with duckdb.connect() as connection:
        rows = connection.execute(
            "DESCRIBE SELECT * FROM read_parquet(?)", [str(parquet_path.resolve())]
        ).fetchall()
    return {str(row[0]): str(row[1]) for row in rows}
