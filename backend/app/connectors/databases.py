"""Copy one table from PostgreSQL or MySQL into a Parquet file.

The session is read-only, and the only statements are fixed queries on the catalogue and one
SELECT, whose names come from that catalogue. The password is used for the connection and never
stored. Questions are then answered from the copy, so the database sees no further load.
"""

import json
import logging
import os
import ssl
import tempfile
from abc import ABC, abstractmethod
from collections.abc import Iterable, Iterator, Sequence
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import duckdb
import psycopg
import pymysql  # type: ignore[import-untyped]
import pymysql.cursors  # type: ignore[import-untyped]
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from app.connectors.errors import ConnectorError, SourceTooLargeError

logger = logging.getLogger(__name__)

CONNECT_TIMEOUT_SECONDS = 10
QUERY_TIMEOUT_SECONDS = 120
FETCH_ROWS = 1000
MAX_TABLES = 1000
MAX_ROW_BYTES = 16 * 1024 * 1024
_BINARY = ("bytea", "blob", "tinyblob", "mediumblob", "longblob", "binary", "varbinary", "bit")
_TYPES = {
    "smallint": "BIGINT",
    "integer": "BIGINT",
    "int": "BIGINT",
    "tinyint": "BIGINT",
    "mediumint": "BIGINT",
    "bigint": "BIGINT",
    "year": "BIGINT",
    "real": "DOUBLE",
    "float": "DOUBLE",
    "double": "DOUBLE",
    "double precision": "DOUBLE",
    "numeric": "DOUBLE",
    "decimal": "DOUBLE",
    "boolean": "BOOLEAN",
    "date": "DATE",
    "datetime": "TIMESTAMP",
    "timestamp": "TIMESTAMP",
    "timestamp without time zone": "TIMESTAMP",
    "timestamp with time zone": "TIMESTAMP",
}


class DatabaseConnection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["postgresql", "mysql"]
    # No commas or slashes: libpq reads those as a list of hosts or a socket folder.
    host: str = Field(min_length=1, max_length=253, pattern=r"^[A-Za-z0-9._:-]+$")
    port: int | None = Field(default=None, ge=1, le=65535)
    database: str = Field(min_length=1, max_length=128)
    user: str = Field(min_length=1, max_length=128)
    password: SecretStr = SecretStr("")
    require_tls: bool = Field(
        default=False, description="Refuse an unencrypted connection. Certificates are not checked."
    )


class TableInfo(BaseModel):
    schema_name: str
    name: str
    is_view: bool


class _Column(BaseModel):
    name: str
    dtype: str
    precision: int | None = None
    scale: int | None = None

    @property
    def target(self) -> str:
        """The DuckDB type to try. Values that do not fit it leave the column as text."""
        if self.dtype in {"numeric", "decimal"} and self.precision and self.precision <= 38:
            return f"DECIMAL({self.precision},{max(0, self.scale or 0)})"
        return _TYPES.get(self.dtype, "VARCHAR")


class _Source(ABC):
    """An open read-only session."""

    @abstractmethod
    def rows(self, sql: str, params: Sequence[Any] = ()) -> Iterator[tuple[Any, ...]]: ...

    @abstractmethod
    def quote(self, name: str) -> str: ...

    @abstractmethod
    def close(self) -> None: ...

    tables_sql: str
    columns_sql: str


class _Postgres(_Source):
    tables_sql = (
        "SELECT table_schema, table_name, table_type <> 'BASE TABLE' FROM information_schema.tables "
        "WHERE table_schema NOT IN ('pg_catalog', 'information_schema') "
        f"ORDER BY table_schema, table_name LIMIT {MAX_TABLES}"
    )
    columns_sql = (
        "SELECT column_name, data_type, numeric_precision, numeric_scale "
        "FROM information_schema.columns WHERE table_schema = %s AND table_name = %s "
        "ORDER BY ordinal_position"
    )

    def __init__(self, settings: DatabaseConnection) -> None:
        self.connection = psycopg.connect(
            host=settings.host,
            port=settings.port or 5432,
            dbname=settings.database,
            user=settings.user,
            password=settings.password.get_secret_value(),
            sslmode="require" if settings.require_tls else "prefer",
            connect_timeout=CONNECT_TIMEOUT_SECONDS,
            passfile=os.devnull,  # Never fall back to passwords of the server's own user.
            application_name="OpenAnalyst",
            options=f"-c statement_timeout={QUERY_TIMEOUT_SECONDS * 1000}",
        )
        self.connection.read_only = True

    def rows(self, sql: str, params: Sequence[Any] = ()) -> Iterator[tuple[Any, ...]]:
        # A named cursor stays on the server, so a big table is not loaded into memory.
        with self.connection.cursor(name="openanalyst") as cursor:
            cursor.itersize = FETCH_ROWS
            cursor.execute(sql.encode(), params or None)
            yield from cursor

    def quote(self, name: str) -> str:
        return '"' + name.replace('"', '""') + '"'

    def close(self) -> None:
        self.connection.close()


class _MySQL(_Source):
    tables_sql = (
        "SELECT table_schema, table_name, table_type <> 'BASE TABLE' FROM information_schema.tables "
        f"WHERE table_schema = DATABASE() ORDER BY table_name LIMIT {MAX_TABLES}"
    )
    columns_sql = (
        "SELECT column_name, data_type, numeric_precision, numeric_scale "
        "FROM information_schema.columns "
        "WHERE table_schema = %s AND table_schema = DATABASE() AND table_name = %s "
        "ORDER BY ordinal_position"
    )

    def __init__(self, settings: DatabaseConnection) -> None:
        context = None
        if settings.require_tls:
            context = ssl.create_default_context()
            context.check_hostname = False
            context.verify_mode = ssl.CERT_NONE
        self.connection = pymysql.connect(
            host=settings.host,
            port=settings.port or 3306,
            database=settings.database,
            user=settings.user,
            password=settings.password.get_secret_value(),
            ssl=context,
            charset="utf8mb4",
            connect_timeout=CONNECT_TIMEOUT_SECONDS,
            read_timeout=QUERY_TIMEOUT_SECONDS,
            local_infile=False,  # A hostile server could otherwise ask for our files.
            cursorclass=pymysql.cursors.SSCursor,
        )
        with self.connection.cursor() as cursor:
            cursor.execute("SET SESSION TRANSACTION READ ONLY")
            cursor.execute("START TRANSACTION")

    def rows(self, sql: str, params: Sequence[Any] = ()) -> Iterator[tuple[Any, ...]]:
        with self.connection.cursor() as cursor:
            cursor.execute(sql, tuple(params) or None)
            while batch := cursor.fetchmany(FETCH_ROWS):
                yield from batch

    def quote(self, name: str) -> str:
        return "`" + name.replace("`", "``") + "`"

    def close(self) -> None:
        # Drop the socket. close() would first read the rest of an unfinished result.
        self.connection._force_close()


def _open(settings: DatabaseConnection) -> _Source:
    return _Postgres(settings) if settings.kind == "postgresql" else _MySQL(settings)


def _explain(error: Exception) -> ConnectorError:
    """Say what to check, without the driver's text, which can hold addresses and SQL."""
    state = getattr(error, "sqlstate", None) or ""
    code = error.args[0] if error.args and isinstance(error.args[0], int) else None
    text = str(error).lower()
    logger.warning(
        "Database connector failed",
        extra={"error": type(error).__name__, "sqlstate": state, "code": code},
    )
    if state.startswith("28") or code in {1044, 1045} or "password authentication" in text:
        return ConnectorError("The database refused this user name or password")
    if state == "3D000" or code == 1049 or ("database" in text and "does not exist" in text):
        return ConnectorError("There is no database with this name")
    if state == "42501" or code in {1142, 1143}:
        return ConnectorError("This user may not read that table")
    if state == "57014" or code == 3024 or "timed out" in text:
        return ConnectorError("The database took too long to answer")
    if "ssl" in text or "tls" in text:
        return ConnectorError("The database does not accept an encrypted connection")
    if isinstance(error, psycopg.OperationalError | pymysql.err.OperationalError | OSError):
        return ConnectorError("Could not reach the database. Check the host, port and firewall")
    return ConnectorError("The database could not run the query")


_DRIVER_ERRORS = (psycopg.Error, pymysql.err.MySQLError, OSError, UnicodeError)


def list_tables(settings: DatabaseConnection) -> list[TableInfo]:
    try:
        source = _open(settings)
        try:
            return [
                TableInfo(schema_name=schema, name=name, is_view=bool(is_view))
                for schema, name, is_view in source.rows(source.tables_sql)
            ]
        finally:
            source.close()
    except _DRIVER_ERRORS as error:
        raise _explain(error) from None


def _text(value: object) -> str | None:
    if value is None:
        return None
    if isinstance(value, datetime) and value.tzinfo:
        value = value.astimezone(UTC).replace(tzinfo=None)
    if isinstance(value, dict | list):
        return json.dumps(value, default=str, ensure_ascii=False)
    return str(value)


def _spool(rows: Iterable[tuple[Any, ...]], path: Path, max_bytes: int) -> int:
    """Write rows as JSON lines, which keep the difference between NULL and empty text."""
    count = written = 0
    with path.open("w", encoding="utf-8") as output:
        for row in rows:
            cells = {f"c{index}": _text(value) for index, value in enumerate(row)}
            written += output.write(json.dumps(cells) + "\n")
            if written > max_bytes:
                raise SourceTooLargeError(
                    f"The table is larger than {max_bytes // 1024**2} MB. "
                    "Create a view with fewer rows or columns and import that"
                )
            count += 1
    return count


def unique_names(names: Iterable[str]) -> list[str]:
    """DuckDB ignores case in names, so "Id" and "id" cannot both stay."""
    seen: set[str] = set()
    unique = []
    for name in names:
        candidate, number = name, 2
        while candidate.lower() in seen:
            candidate, number = f"{name}_{number}", number + 1
        seen.add(candidate.lower())
        unique.append(candidate)
    return unique


def write_parquet(
    columns: Sequence[_Column], rows: Iterable[tuple[Any, ...]], destination: Path, max_bytes: int
) -> int:
    """Store rows with the types of the source. Returns the number of rows."""
    with tempfile.TemporaryDirectory(dir=destination.parent) as folder:
        spool = Path(folder) / "rows.jsonl"
        count = _spool(rows, spool, max_bytes)
        if count == 0:
            raise ConnectorError("The table has no rows")
        shape = ", ".join(f"'c{index}': 'VARCHAR'" for index in range(len(columns)))
        connection = duckdb.connect(database=":memory:")
        try:
            connection.execute(
                "CREATE TABLE spooled AS SELECT * FROM read_json(?, format='newline_delimited', "
                f"columns={{{shape}}}, maximum_object_size={MAX_ROW_BYTES})",
                [str(spool)],
            )
            selected = []
            for index, name in enumerate(unique_names(column.name for column in columns)):
                raw, target = f"c{index}", columns[index].target
                fits = connection.execute(
                    f"SELECT count({raw}) = count(TRY_CAST({raw} AS {target})) FROM spooled"
                ).fetchone()
                value = f"CAST({raw} AS {target})" if fits and fits[0] else raw
                quoted = '"' + name.replace('"', '""') + '"'
                selected.append(f"{value} AS {quoted}")
            file = str(destination.resolve()).replace("'", "''")
            connection.execute(
                f"COPY (SELECT {', '.join(selected)} FROM spooled) TO '{file}' (FORMAT PARQUET)"
            )
        except duckdb.Error:
            logger.warning("Could not store an imported table", exc_info=True)
            raise ConnectorError("The rows of this table could not be stored") from None
        finally:
            connection.close()
    return count


def import_table(
    settings: DatabaseConnection, schema: str, table: str, destination: Path, max_bytes: int
) -> int:
    """Copy a table or view to `destination`. Binary columns are left out."""
    try:
        source = _open(settings)
        try:
            columns = [
                _Column(name=name, dtype=str(dtype).lower(), precision=precision, scale=scale)
                for name, dtype, precision, scale in source.rows(
                    source.columns_sql, [schema, table]
                )
            ]
            columns = [column for column in columns if column.dtype not in _BINARY]
            if not columns:
                raise ConnectorError("There is no such table, or it has no readable columns")
            names = ", ".join(source.quote(column.name) for column in columns)
            sql = f"SELECT {names} FROM {source.quote(schema)}.{source.quote(table)}"
            return write_parquet(columns, source.rows(sql), destination, max_bytes)
        finally:
            with suppress(*_DRIVER_ERRORS):
                source.close()
    except _DRIVER_ERRORS as error:
        raise _explain(error) from None
