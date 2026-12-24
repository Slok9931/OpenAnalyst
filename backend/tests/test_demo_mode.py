from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.api.v1 import demo
from app.core import quotas
from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.data.lifecycle import clean_up
from app.llm.demo_client import DemoLLMClient
from app.llm.errors import LLMConfigurationError
from app.llm.factory import get_llm_client
from app.llm.providers import build_llm_config
from app.main import app
from app.models import Dashboard, Dataset, Metric, User
from tests.test_ask_endpoint import sign_up

MODEL = {"provider": "demo", "model": "demo-analyst"}


class NoModel:
    """Fails the test when a demo question would reach a real provider."""


@pytest.fixture
def demo_on(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> TestClient:
    monkeypatch.setattr(get_settings(), "demo_mode", True)
    app.dependency_overrides[get_llm_client] = lambda: DemoLLMClient(NoModel())  # type: ignore[arg-type]
    quotas.demos.clear()
    yield client
    quotas.demos.clear()


@pytest.fixture
def db(client: TestClient) -> Session:
    sessions = app.dependency_overrides[get_db]()
    yield next(sessions)
    sessions.close()


def visit(client: TestClient) -> dict[str, str]:
    response = client.post("/api/v1/demo")
    assert response.status_code == 201, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def datasets(client: TestClient, headers: dict[str, str]) -> dict[str, str]:
    items = client.get("/api/v1/datasets", headers=headers).json()["items"]
    return {item["name"]: item["id"] for item in items}


def test_without_the_setting_there_is_no_demo(client: TestClient) -> None:
    assert client.get("/api/v1/auth/options").json() == {"registration": True, "demo": False}
    assert client.post("/api/v1/demo").status_code == 404
    with pytest.raises(LLMConfigurationError, match="Unknown provider"):
        build_llm_config("demo", "demo-analyst")


def test_a_visitor_gets_answers_without_a_key(demo_on: TestClient) -> None:
    headers = visit(demo_on)
    assert demo_on.get("/api/v1/auth/options").json()["demo"] is True
    ids = datasets(demo_on, headers)
    assert list(ids) == ["store_orders", "customers", "marketing_spend"]

    question = "Which region brings in the most revenue?"
    body = {"question": question, "provider": MODEL}
    events = demo_on.post(
        f"/api/v1/datasets/{ids['store_orders']}/ask", headers=headers, json=body
    ).text
    assert "event: done" in events and "event: error" not in events
    assert "highest revenue" in events

    boards = demo_on.get("/api/v1/dashboards", headers=headers).json()["items"]
    assert [board["name"] for board in boards] == ["Store overview", "Marketing performance"]
    board = demo_on.get(f"/api/v1/dashboards/{boards[0]['id']}", headers=headers).json()
    assert len(board["items"]) == 5 and all(item["result"]["rows"] for item in board["items"])
    assert (
        demo_on.post(f"/api/v1/dashboards/{board['id']}/refresh", headers=headers).json()["items"][
            0
        ]["error"]
        is None
    )
    assert demo_on.post("/api/v1/providers/test", headers=headers, json=MODEL).json()["ok"]


def test_visitors_do_not_see_each_other(demo_on: TestClient) -> None:
    first, second = visit(demo_on), visit(demo_on)
    dataset = datasets(demo_on, first)["customers"]
    assert demo_on.get(f"/api/v1/datasets/{dataset}", headers=second).status_code == 404
    assert demo_on.delete(f"/api/v1/datasets/{dataset}", headers=first).status_code == 204
    assert "customers" in datasets(demo_on, second)


def test_a_visitor_puts_nothing_of_their_own_on_the_server(demo_on: TestClient) -> None:
    headers = visit(demo_on)
    file = {"file": ("s.csv", b"a\n1\n", "text/csv")}
    board = demo_on.get("/api/v1/dashboards", headers=headers).json()["items"][0]["id"]
    for refused in (
        demo_on.post("/api/v1/datasets", headers=headers, files=file),
        demo_on.post(f"/api/v1/dashboards/{board}/shares", headers=headers, json={}),
        demo_on.post("/api/v1/billing/orders", headers=headers, json={"period": "monthly"}),
    ):
        assert refused.status_code == 403, refused.text
        assert "not available in the demo" in refused.text


def test_an_account_ends_after_its_day(demo_on: TestClient, db: Session, tmp_path: Path) -> None:
    keep = sign_up(demo_on, "real@example.com")
    headers = visit(demo_on)
    files = tmp_path / "uploads"
    assert len(list(files.glob("*.parquet"))) == 3

    past = datetime.now(UTC) - timedelta(minutes=1)
    db.execute(update(User).where(User.expires_at.is_not(None)).values(expires_at=past))
    db.commit()
    assert demo_on.get("/api/v1/auth/me", headers=headers).status_code == 401

    report = clean_up(db, files, conversation_days=0, usage_days=0)
    assert report.demo_accounts == 1
    assert db.scalars(select(User.email)).all() == ["real@example.com"]
    for model in (Dataset, Dashboard, Metric):
        assert db.scalar(select(func.count()).select_from(model)) == 0
    assert not list(files.glob("*.parquet"))
    assert demo_on.get("/api/v1/auth/me", headers=keep).json()["expires_at"] is None


def test_nobody_can_fill_the_server_with_demos(
    demo_on: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    visit(demo_on)
    monkeypatch.setattr(demo, "MAX_ACCOUNTS", 1)
    assert demo_on.post("/api/v1/demo").status_code == 503
    monkeypatch.setattr(demo, "PER_ADDRESS_AND_HOUR", 2)
    assert demo_on.post("/api/v1/demo").status_code == 429


def test_a_demo_that_cannot_be_filled_leaves_nothing(
    demo_on: TestClient, db: Session, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    content = demo.sample()
    broken = content._replace(boards=[("Bad", [("no such table", {})])])
    monkeypatch.setattr(demo, "sample", lambda: broken)
    with TestClient(app, raise_server_exceptions=False) as quiet:
        assert quiet.post("/api/v1/demo").status_code == 500
    assert db.scalar(select(func.count()).select_from(User)) == 0


def test_a_demo_server_stores_no_keys() -> None:
    with pytest.raises(ValidationError, match="KEY_STORAGE_MODE=browser"):
        Settings(_env_file=None, demo_mode=True, key_storage_mode="server")
