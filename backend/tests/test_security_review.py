"""One test for each problem the security review found."""

import time
import zipfile
from io import BytesIO
from pathlib import Path

import duckdb
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core import login_guard as guard_module
from app.core.database import get_db
from app.data import duckdb_store
from app.main import app
from app.models import User
from tests.test_ask_endpoint import sign_up

LOGIN = "/api/v1/auth/login"


def try_password(client: TestClient, password: str, email: str = "a@example.com") -> int:
    return client.post(LOGIN, json={"email": email, "password": password}).status_code


def test_password_guessing_is_slowed_down(client: TestClient) -> None:
    sign_up(client, "a@example.com")
    sign_up(client, "b@example.com")
    assert [try_password(client, f"wrong-guess-{n}") for n in range(11)] == [401] * 10 + [429]
    # Even the right password waits, or guessing would still pay off.
    assert try_password(client, "a-strong-password") == 429
    assert try_password(client, "a-strong-password", "b@example.com") == 200


def test_a_successful_sign_in_starts_the_count_again(client: TestClient) -> None:
    sign_up(client, "a@example.com")
    for _ in range(2):
        for n in range(9):
            assert try_password(client, f"wrong-guess-{n}") == 401
        assert try_password(client, "a-strong-password") == 200


def test_guessing_from_many_addresses_is_also_limited(monkeypatch: pytest.MonkeyPatch) -> None:
    guard = guard_module.LoginGuard()
    for n in range(guard_module.MAX_FOR_ACCOUNT):
        assert guard.seconds_to_wait("a", f"10.0.0.{n}") == 0
        guard.failed("a", f"10.0.0.{n}")
    assert guard.seconds_to_wait("a", "10.9.9.9") > 0
    assert guard.seconds_to_wait("b", "10.9.9.9") == 0
    later = time.monotonic() + guard_module.WINDOW_SECONDS + 1
    monkeypatch.setattr(guard_module.time, "monotonic", lambda: later)
    assert guard.seconds_to_wait("a", "10.9.9.9") == 0


def test_an_unknown_email_costs_the_same_work(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from app.api.v1 import auth

    checked: list[str] = []
    monkeypatch.setattr(auth, "verify_password", lambda _, stored: bool(checked.append(stored)))
    assert try_password(client, "whatever-1", "nobody@example.com") == 401
    assert len(checked) == 1


def test_a_disabled_account_cannot_renew_its_session(client: TestClient) -> None:
    body = {"email": "a@example.com", "password": "a-strong-password"}
    tokens = client.post("/api/v1/auth/register", json=body).json()
    db = next(app.dependency_overrides[get_db]())
    db.scalar(select(User)).is_active = False
    db.commit()
    renewed = client.post("/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert renewed.status_code == 401


def test_a_parquet_file_with_too_many_rows_is_refused(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(duckdb_store, "MAX_ROWS", 1000)
    bomb = tmp_path / "bomb.parquet"
    duckdb.sql("SELECT 1 AS n FROM range(1001)").write_parquet(str(bomb))
    response = client.post(
        "/api/v1/datasets",
        headers=sign_up(client, "a@example.com"),
        files={"file": ("bomb.parquet", bomb.read_bytes(), "application/octet-stream")},
    )
    assert response.status_code == 413
    assert "1,000 rows" in response.json()["error"]["message"]
    assert list((tmp_path / "uploads").iterdir()) == []


def test_a_workbook_that_unpacks_to_too_much_is_refused(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(duckdb_store, "MAX_WORKBOOK_BYTES", 1_000_000)
    stream = BytesIO()
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", "")
        archive.writestr("xl/workbook.xml", "")
        archive.writestr("xl/sharedStrings.xml", b"0" * 5_000_000)
    assert len(stream.getvalue()) < 20_000
    response = client.post(
        "/api/v1/datasets",
        headers=sign_up(client, "a@example.com"),
        files={"file": ("bomb.xlsx", stream.getvalue(), "application/octet-stream")},
    )
    assert response.status_code == 413
