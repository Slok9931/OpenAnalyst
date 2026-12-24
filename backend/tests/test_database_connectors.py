"""Runs against real servers: set TEST_POSTGRES_URL and TEST_MYSQL_URL, as CI does."""

import os
from collections.abc import Iterator
from datetime import UTC, date, datetime
from decimal import Decimal
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import duckdb
import psycopg
import pymysql
import pytest
from fastapi.testclient import TestClient

from app.api.v1.datasets import get_max_upload_bytes
from app.connectors import databases
from app.connectors.databases import DatabaseConnection, import_table, list_tables
from app.connectors.errors import ConnectorError, SourceTooLargeError
from app.core.config import Settings, get_settings
from app.main import app
from tests.test_ask_endpoint import sign_up

URLS = {"postgresql": "TEST_POSTGRES_URL", "mysql": "TEST_MYSQL_URL"}
TYPES = {
    "postgresql": "id INTEGER, amount NUMERIC(10,2), day DATE, at TIMESTAMPTZ, zip VARCHAR(10), "
    "note TEXT, raw BYTEA, ok BOOLEAN",
    "mysql": "id INTEGER, amount DECIMAL(10,2), day DATE, at DATETIME, zip VARCHAR(10), "
    "note TEXT, raw BLOB, ok TINYINT",
}
ROWS = [
    (
        1,
        Decimal("10.50"),
        date(2024, 1, 2),
        datetime(2024, 1, 2, 3, 4),
        "01234",
        'a "b"\n',
        b"\0",
        1,
    ),
    (2, None, None, None, "", None, None, None),
    (3, Decimal("-0.05"), date(1999, 12, 31), datetime(2024, 6, 1), "é,;", "\\N", b"x", 0),
]


@pytest.fixture(params=sorted(URLS))
def server(request: pytest.FixtureRequest) -> Iterator[DatabaseConnection]:
    url = os.environ.get(URLS[request.param])
    if not url:
        pytest.skip(f"{URLS[request.param]} is not set")
    parts = urlsplit(url)
    settings = DatabaseConnection(
        kind=request.param,
        host=parts.hostname,
        port=parts.port,
        database=parts.path[1:],
        user=parts.username,
        password=parts.password or "",
    )
    execute(settings, 'DROP TABLE IF EXISTS "odd ""name%s"', "DROP TABLE IF EXISTS empty_one")
    execute(settings, f'CREATE TABLE "odd ""name%s" ({TYPES[settings.kind]})')
    rows = [(*row[:3], stamp(row[3], settings), *row[4:7], flag(row[7], settings)) for row in ROWS]
    insert(settings, rows)
    execute(settings, "CREATE TABLE empty_one (id INTEGER)")
    yield settings


def stamp(value: datetime | None, settings: DatabaseConnection) -> datetime | None:
    return value.replace(tzinfo=UTC) if value and settings.kind == "postgresql" else value


def flag(value: int | None, settings: DatabaseConnection) -> int | bool | None:
    return bool(value) if value is not None and settings.kind == "postgresql" else value


def connect(settings: DatabaseConnection) -> Any:
    details = {
        "host": settings.host,
        "port": settings.port,
        "user": settings.user,
        "password": settings.password.get_secret_value(),
    }
    if settings.kind == "postgresql":
        return psycopg.connect(dbname=settings.database, autocommit=True, **details)
    mode = "ANSI_QUOTES"
    return pymysql.connect(database=settings.database, autocommit=True, sql_mode=mode, **details)


def execute(settings: DatabaseConnection, *statements: str) -> None:
    with connect(settings) as connection, connection.cursor() as cursor:
        for statement in statements:
            cursor.execute(statement)


def insert(settings: DatabaseConnection, rows: list[tuple[Any, ...]]) -> None:
    marks = ", ".join(["%s"] * len(rows[0]))
    with connect(settings) as connection, connection.cursor() as cursor:
        for row in rows:
            cursor.execute(f'INSERT INTO "odd ""name%%s" VALUES ({marks})', row)


def schema_of(settings: DatabaseConnection) -> str:
    return "public" if settings.kind == "postgresql" else settings.database


NAME = 'odd "name%s'


def test_lists_and_copies_a_table_with_its_types(
    server: DatabaseConnection, tmp_path: Path
) -> None:
    listed = {(t.schema_name, t.name): t.is_view for t in list_tables(server)}
    assert listed[(schema_of(server), NAME)] is False

    file = tmp_path / "t.parquet"
    assert import_table(server, schema_of(server), NAME, file, 10**6) == 3

    table = duckdb.read_parquet(str(file))
    types = dict(zip(table.columns, map(str, table.types), strict=True))
    assert "raw" not in types
    assert types["amount"] == "DECIMAL(10,2)" and types["zip"] == "VARCHAR"
    assert (types["id"], types["day"], types["at"]) == ("BIGINT", "DATE", "TIMESTAMP")
    rows = table.order("id").fetchall()
    assert [row[:6] for row in rows] == [row[:6] for row in ROWS]
    assert rows[0][6] == 1 and rows[1][6] is None


def test_the_session_cannot_write(server: DatabaseConnection) -> None:
    source = databases._open(server)
    try:
        with pytest.raises((psycopg.Error, pymysql.err.MySQLError)):
            list(source.rows("INSERT INTO empty_one VALUES (1)"))
        if server.kind == "mysql":
            with pytest.raises(pymysql.err.MySQLError):
                list(source.rows("DELETE FROM empty_one"))
    finally:
        source.close()


def test_explains_failures_without_details(server: DatabaseConnection, tmp_path: Path) -> None:
    file, schema = tmp_path / "t.parquet", schema_of(server)
    with pytest.raises(ConnectorError, match="no such table"):
        import_table(server, schema, "missing", file, 10**6)
    with pytest.raises(ConnectorError, match="no rows"):
        import_table(server, schema, "empty_one", file, 10**6)
    with pytest.raises(SourceTooLargeError):
        import_table(server, schema, NAME, file, 100)
    with pytest.raises(ConnectorError, match="no database"):
        list_tables(server.model_copy(update={"database": "missing_db"}))
    with pytest.raises(ConnectorError, match="Could not reach") as failure:
        list_tables(server.model_copy(update={"port": 1}))
    assert str(server.host) not in str(failure.value)
    assert not file.exists()


def test_wrong_password(server: DatabaseConnection) -> None:
    if not server.password.get_secret_value():
        pytest.skip("This server accepts any password")
    wrong = {"password": type(server.password)("wrong-secret")}
    with pytest.raises(ConnectorError, match="refused this user") as failure:
        list_tables(server.model_copy(update=wrong))
    assert "wrong-secret" not in str(failure.value)


def test_imports_over_the_api(client: TestClient, server: DatabaseConnection) -> None:
    headers = sign_up(client, "a@example.com")
    connection = {**server.model_dump(), "password": server.password.get_secret_value()}

    tables = client.post("/api/v1/connectors/database/tables", headers=headers, json=connection)
    assert NAME in [table["name"] for table in tables.json()["tables"]]
    body = {"connection": connection, "schema_name": schema_of(server), "table": NAME}
    url = "/api/v1/connectors/database/import"
    created = client.post(url, headers=headers, json=body)

    assert created.status_code == 201, created.text
    assert created.json()["row_count"] == 3 and created.json()["file_format"] == server.kind
    preview = client.get(f"/api/v1/datasets/{created.json()['id']}/preview", headers=headers)
    assert preview.json()["rows"][0]["zip"] == "01234"

    app.dependency_overrides[get_max_upload_bytes] = lambda: 10
    assert client.post(url, headers=headers, json=body).status_code == 413


@pytest.mark.parametrize(
    "change",
    [
        {"host": "/var/run/postgresql"},
        {"host": "a,b"},
        {"host": "a b"},
        {"kind": "sqlite"},
        {"port": 0},
        {"extra": 1},
    ],
)
def test_rejects_strange_connections(client: TestClient, change: dict[str, object]) -> None:
    headers = sign_up(client, "a@example.com")
    body = {"kind": "mysql", "host": "h", "database": "d", "user": "u", "password": "hush-hush"}
    url = "/api/v1/connectors/database/tables"
    response = client.post(url, headers=headers, json={**body, **change})
    assert response.status_code == 422 and "hush-hush" not in response.text
    assert client.post(url, json=body).status_code == 401


def test_databases_can_be_turned_off(client: TestClient) -> None:
    headers = sign_up(client, "a@example.com")
    settings = Settings(_env_file=None, database_connectors_enabled=False)
    app.dependency_overrides[get_settings] = lambda: settings
    body = {"kind": "mysql", "host": "h", "database": "d", "user": "u"}
    response = client.post("/api/v1/connectors/database/tables", headers=headers, json=body)
    app.dependency_overrides.pop(get_settings)
    assert response.status_code == 403


def test_values_that_do_not_fit_leave_the_column_as_text(tmp_path: Path) -> None:
    columns = [
        databases._Column(name="Id", dtype="bigint"),
        databases._Column(name="id", dtype="date"),
        databases._Column(name="tags", dtype="ARRAY"),
    ]
    rows = [(1, "0000-00-00", ["a", 1]), (2, date(2024, 1, 1), None)]
    file = tmp_path / "t.parquet"
    databases.write_parquet(columns, iter(rows), file, 10**6)
    table = duckdb.read_parquet(str(file))
    assert table.columns == ["Id", "id_2", "tags"]
    assert table.fetchall() == [(1, "0000-00-00", '["a", 1]'), (2, "2024-01-01", None)]
