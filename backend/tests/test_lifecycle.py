"""Deleted data is really gone, and old data does not pile up."""

import os
import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import cleanup
from app.core.config import Settings
from app.core.database import get_db
from app.data.lifecycle import clean_up
from app.main import app
from app.models import (
    Base,
    Conversation,
    DashboardItem,
    Dataset,
    Feedback,
    LLMCall,
    Message,
    Payment,
    ProviderConfig,
    RevokedRefreshToken,
    ShareLink,
    User,
)
from tests.test_ask_endpoint import SQL, FakeClient, ask, fake, sign_up, upload

__all__ = ["fake"]

PASSWORD = "a-strong-password"
DELETE = "/api/v1/auth/delete-account"


@pytest.fixture
def db(client: TestClient) -> Iterator[Session]:
    session = next(app.dependency_overrides[get_db]())
    yield session
    session.close()


def fill(
    client: TestClient, headers: dict[str, str], fake: FakeClient, db: Session
) -> tuple[str, str]:
    """One of everything a user can have. Gives the dataset and the conversation."""
    user_id = UUID(client.get("/api/v1/auth/me", headers=headers).json()["id"])

    def post(path: str, body: dict[str, object]) -> dict[str, str]:
        response = client.post(f"/api/v1/{path}", headers=headers, json=body)
        assert response.status_code in (200, 201), response.text
        return dict(response.json())

    dataset = upload(client, headers)
    fake.replies = [f"```sql\n{SQL}\n```", "South has the most."]
    events = dict(ask(client, headers, dataset))
    conversation = events["conversation"]["id"]
    rated = f"/api/v1/conversations/{conversation}/messages/{events['done']['message_id']}/feedback"
    body = {"rating": "up", "use_as_example": True}
    assert client.put(rated, headers=headers, json=body).is_success
    board = post("dashboards", {"name": "Board"})["id"]
    post(f"dashboards/{board}/items", {"dataset_id": dataset, "title": "t", "sql": SQL})
    post(f"dashboards/{board}/shares", {"expires_in_days": 7})
    post("metrics", {"name": "revenue", "expression": "SUM(amount)"})
    db.add(
        Payment(owner_id=user_id, period="month", days=30, amount=49900, currency="INR",
                order_id=f"order_{uuid4().hex}", status="paid")
    )  # fmt: skip
    db.add(ProviderConfig(owner_id=user_id, name="p", provider="groq", model="m"))
    db.add(RevokedRefreshToken(jti=str(uuid4()), subject_id=str(user_id), expires_at=_days(1)))
    db.commit()
    return dataset, conversation


def _days(count: int) -> datetime:
    return datetime.now(UTC) + timedelta(days=count)


def counts(db: Session) -> dict[str, int]:
    db.expire_all()
    return {
        table.name: db.scalar(select(func.count()).select_from(table)) or 0
        for table in Base.metadata.sorted_tables
    }


def test_deleting_an_account_removes_everything_of_that_user_only(
    client: TestClient, fake: FakeClient, db: Session, tmp_path: Path
) -> None:
    leaving, staying = sign_up(client, "a@example.com"), sign_up(client, "b@example.com")
    fill(client, staying, fake, db)
    before = counts(db)
    assert all(before.values()), "a table without a record would not be tested"
    fill(client, leaving, fake, db)
    assert len(list((tmp_path / "uploads").glob("*.parquet"))) == 2

    response = client.post(DELETE, headers=leaving, json={"password": PASSWORD})

    assert response.status_code == 204, response.text
    after = counts(db)
    # The payment stays for the books, but no longer says whose it was.
    assert after.pop("payments") == before.pop("payments") + 1
    assert after == before | {"users": 1}
    assert db.scalar(select(func.count()).where(Payment.owner_id.is_(None))) == 1
    assert len(list((tmp_path / "uploads").glob("*.parquet"))) == 1
    assert client.get("/api/v1/auth/me", headers=leaving).status_code == 401
    assert client.get("/api/v1/datasets", headers=staying).json()["items"]


def test_deleting_an_account_needs_the_password(client: TestClient, db: Session) -> None:
    headers = sign_up(client, "a@example.com")
    for _ in range(10):
        response = client.post(DELETE, headers=headers, json={"password": "wrong-guess"})
        assert response.status_code == 403
    # Guessing is limited here as well, or this would be a way around the limit at sign-in.
    response = client.post(DELETE, headers=headers, json={"password": PASSWORD})
    assert response.status_code == 429
    assert counts(db)["users"] == 1


def test_deleting_a_dataset_removes_the_rows_in_its_answers(
    client: TestClient, fake: FakeClient, db: Session
) -> None:
    headers = sign_up(client, "a@example.com")
    dataset, conversation = fill(client, headers, fake, db)
    calls = counts(db)["llm_calls"]

    assert client.delete(f"/api/v1/datasets/{dataset}", headers=headers).status_code == 204

    for model in (Dataset, Conversation, Message, Feedback, DashboardItem):
        assert db.scalar(select(func.count()).select_from(model)) == 0, model
    assert counts(db)["llm_calls"] == calls  # Still counted on the usage page.
    assert client.get(f"/api/v1/conversations/{conversation}", headers=headers).status_code == 404


def test_the_cleanup_removes_only_what_is_past_its_time(
    client: TestClient, fake: FakeClient, db: Session, tmp_path: Path
) -> None:
    headers = sign_up(client, "a@example.com")
    fill(client, headers, fake, db)
    folder = tmp_path / "uploads"
    before = counts(db)

    def run(conversations: int = 30) -> dict[str, int]:
        report = clean_up(db, folder, conversation_days=conversations, usage_days=400)
        return {name: count for name, count in report.model_dump().items() if count}

    assert run() == {}
    assert counts(db) == before

    user = db.scalars(select(User)).one()
    db.add(RevokedRefreshToken(jti=str(uuid4()), subject_id=str(user.id), expires_at=_days(-1)))
    db.scalars(select(ShareLink)).one().expires_at = _days(-1)
    old = Conversation(owner_id=user.id, dataset_id=db.scalars(select(Dataset.id)).one(), title="o")
    orphan = Conversation(owner_id=user.id, dataset_id=None, title="orphan")
    db.add_all([old, orphan])
    db.flush()
    old.updated_at = _days(-31)
    call = db.scalars(select(LLMCall)).first()
    assert call is not None
    call.created_at = _days(-401)
    db.commit()
    # The first is named like the file of a cleaned dataset.
    stray, fresh, other = (folder / f"{uuid4()}.{uuid4().hex}.parquet", folder / f"{uuid4()}.parquet", folder / "notes.txt")  # fmt: skip
    for file in (stray, fresh, other):
        file.write_bytes(b"x")
    for file in (stray, other, *folder.glob("*.parquet")):
        if file != fresh:
            os.utime(file, (time.time() - 3 * 86400,) * 2)

    assert run(conversations=0) == {
        "sessions": 1, "share_links": 1, "usage_records": 1, "conversations": 1, "files": 1,
    }  # fmt: skip
    assert not stray.exists() and fresh.exists() and other.exists()
    assert run(conversations=30) == {"conversations": 1}
    dataset = db.scalars(select(Dataset)).one()
    assert Path(dataset.storage_path).exists()


def test_no_file_is_removed_when_the_database_is_empty(db: Session, tmp_path: Path) -> None:
    file = tmp_path / f"{uuid4()}.parquet"
    file.write_bytes(b"x")
    os.utime(file, (0, 0))
    assert clean_up(db, tmp_path, conversation_days=0, usage_days=0).files == 0
    assert file.exists()


@pytest.mark.parametrize(("environment", "runs"), [("production", True), ("development", False)])
def test_the_cleanup_runs_on_a_real_server_only(
    environment: str, runs: bool, monkeypatch: pytest.MonkeyPatch
) -> None:
    done: list[bool] = []
    settings = Settings(_env_file=None, environment=environment, secret_key="x" * 40)
    monkeypatch.setattr(cleanup, "get_settings", lambda: settings)
    monkeypatch.setattr(cleanup, "FIRST_RUN_SECONDS", 0)
    monkeypatch.setattr(cleanup, "run_once", lambda: done.append(True))
    with TestClient(app):
        time.sleep(0.2)
    assert done == ([True] if runs else [])
