import logging
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, TypeVar
from uuid import UUID

import litellm
import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy import create_engine, inspect, select, text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.v1 import providers as providers_module
from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.llm import (
    CompletionRequest,
    CompletionResponse,
    CostEstimate,
    LLMAuthenticationError,
    StreamChunk,
    StructuredResponse,
    Usage,
)
from app.llm.call_log import record_llm_call, summarize_usage
from app.llm.factory import get_llm_client
from app.main import app
from app.models import Conversation, Dataset, LLMCall, User

T = TypeVar("T", bound=BaseModel)

SUMMARY_URL = "/api/v1/usage/summary"
TEST_URL = "/api/v1/providers/test"
API_KEY = "gsk_usageTrackingKey1234567890abcdefXYZ"


class FakeClient:
    def __init__(self, response: CompletionResponse | None = None) -> None:
        self.response = response or CompletionResponse(
            content="ok",
            model="m",
            usage=Usage(prompt_tokens=100, completion_tokens=20, total_tokens=120),
        )
        self.error: Exception | None = None

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        if self.error is not None:
            raise self.error
        return self.response

    async def complete_structured(
        self, request: CompletionRequest, schema: type[T]
    ) -> StructuredResponse[T]:
        raise NotImplementedError

    def stream(self, request: CompletionRequest) -> AsyncIterator[StreamChunk]:
        raise NotImplementedError


@pytest.fixture
def browser_mode() -> Iterator[None]:
    settings = Settings(_env_file=None, key_storage_mode="browser")
    app.dependency_overrides[get_settings] = lambda: settings
    yield
    app.dependency_overrides.pop(get_settings, None)


@pytest.fixture
def fake(client: TestClient, browser_mode: None) -> FakeClient:
    instance = FakeClient()
    app.dependency_overrides[get_llm_client] = lambda: instance
    return instance


@pytest.fixture
def db(client: TestClient) -> Iterator[Session]:
    session = next(app.dependency_overrides[get_db]())
    yield session
    session.close()


def register(client: TestClient, email: str) -> tuple[dict[str, str], UUID]:
    response = client.post(
        "/api/v1/auth/register", json={"email": email, "password": "a-strong-password"}
    )
    headers = {"Authorization": f"Bearer {response.json()['access_token']}"}
    return headers, UUID(client.get("/api/v1/auth/me", headers=headers).json()["id"])


def inline(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {"provider": "openai", "model": "gpt-4o-mini", "api_key": API_KEY}
    body.update(overrides)
    return body


def add_call(db: Session, owner_id: UUID, **overrides: Any) -> LLMCall:
    values: dict[str, Any] = {
        "owner_id": owner_id,
        "provider": "openai",
        "model": "gpt-4o-mini",
        "purpose": "chat",
        "usage": Usage(prompt_tokens=10, completion_tokens=5, total_tokens=15),
        "cost": CostEstimate(amount_usd=0.001, source="catalog"),
        "latency_ms": 120,
    }
    values.update(overrides)
    return record_llm_call(db, **values)


def test_record_persists_tokens_cost_and_flags(client: TestClient, db: Session) -> None:
    _, owner_id = register(client, "rec@example.com")

    row = add_call(
        db,
        owner_id,
        usage=Usage(prompt_tokens=11, completion_tokens=6, total_tokens=17, estimated=True),
        cost=CostEstimate(amount_usd=None, source="unknown"),
    )

    stored = db.get(LLMCall, row.id)
    assert stored is not None
    assert (stored.prompt_tokens, stored.completion_tokens, stored.total_tokens) == (11, 6, 17)
    assert stored.tokens_estimated is True
    assert stored.cost_usd is None and stored.cost_source == "unknown"
    assert stored.status == "success" and stored.purpose == "chat"
    assert stored.created_at is not None


def test_the_table_stores_no_prompts_responses_or_secrets() -> None:
    columns = {column.name for column in LLMCall.__table__.columns}

    assert columns.isdisjoint({"prompt", "response", "content", "messages", "api_key", "key"})
    assert {"prompt_tokens", "completion_tokens", "cost_usd", "provider", "model"} <= columns


def test_summary_groups_by_provider_and_model_and_totals_everything(
    client: TestClient, db: Session
) -> None:
    _, owner_id = register(client, "sum@example.com")
    add_call(db, owner_id)
    add_call(db, owner_id, cost=CostEstimate(amount_usd=0.002, source="catalog"))
    add_call(db, owner_id, provider="groq", model="llama", cost=CostEstimate())
    add_call(
        db,
        owner_id,
        provider="ollama",
        model="llama3",
        cost=CostEstimate(amount_usd=0.0, source="local"),
    )

    totals, groups = summarize_usage(db, owner_id)

    assert [(g.provider, g.model) for g in groups] == [
        ("groq", "llama"),
        ("ollama", "llama3"),
        ("openai", "gpt-4o-mini"),
    ]
    openai = groups[2]
    assert openai.calls == 2 and openai.total_tokens == 30
    assert openai.cost_usd == pytest.approx(0.003)
    assert groups[0].calls_with_unknown_cost == 1 and groups[0].cost_usd == 0.0
    assert totals.calls == 4
    assert totals.prompt_tokens == 40 and totals.completion_tokens == 20
    assert totals.total_tokens == 60
    assert totals.cost_usd == pytest.approx(0.003)
    assert totals.calls_with_unknown_cost == 1


def test_summary_can_be_limited_to_a_recent_window(client: TestClient, db: Session) -> None:
    _, owner_id = register(client, "window@example.com")
    old = add_call(db, owner_id, model="old-model")
    add_call(db, owner_id, model="new-model")
    old.created_at = datetime.now(UTC) - timedelta(days=40)
    db.commit()

    _, recent = summarize_usage(db, owner_id, datetime.now(UTC) - timedelta(days=30))
    _, everything = summarize_usage(db, owner_id)

    assert [g.model for g in recent] == ["new-model"]
    assert {g.model for g in everything} == {"old-model", "new-model"}


def test_summary_is_empty_for_users_without_calls(client: TestClient, db: Session) -> None:
    _, owner_id = register(client, "empty@example.com")

    totals, groups = summarize_usage(db, owner_id)

    assert groups == []
    assert totals.calls == 0 and totals.cost_usd == 0.0


def test_summary_endpoint_requires_authentication(client: TestClient) -> None:
    assert client.get(SUMMARY_URL).status_code == 401


def test_summary_endpoint_returns_only_the_callers_usage(client: TestClient, db: Session) -> None:
    mine, my_id = register(client, "mine@example.com")
    _, other_id = register(client, "theirs@example.com")
    add_call(db, my_id)
    add_call(db, other_id, model="their-model")
    add_call(db, other_id, model="their-model")

    body = client.get(SUMMARY_URL, headers=mine).json()

    assert body["since"] is None
    assert body["totals"]["calls"] == 1
    assert [g["model"] for g in body["groups"]] == ["gpt-4o-mini"]
    assert body["groups"][0]["provider"] == "openai"


def test_summary_endpoint_accepts_a_days_window(client: TestClient, db: Session) -> None:
    headers, owner_id = register(client, "days@example.com")
    old = add_call(db, owner_id, model="old")
    old.created_at = datetime.now(UTC) - timedelta(days=10)
    db.commit()
    add_call(db, owner_id, model="new")

    week = client.get(SUMMARY_URL, params={"days": 7}, headers=headers).json()
    month = client.get(SUMMARY_URL, params={"days": 30}, headers=headers).json()

    assert [g["model"] for g in week["groups"]] == ["new"]
    assert week["since"] is not None
    assert {g["model"] for g in month["groups"]} == {"old", "new"}


@pytest.mark.parametrize("days", ["0", "-1", "3651", "abc", "1.5"])
def test_summary_endpoint_rejects_invalid_windows(client: TestClient, days: str) -> None:
    headers, _ = register(client, "badwindow@example.com")

    assert client.get(SUMMARY_URL, params={"days": days}, headers=headers).status_code == 422


def test_deleting_a_user_removes_their_usage_rows(client: TestClient, db: Session) -> None:
    _, owner_id = register(client, "cascade@example.com")
    add_call(db, owner_id)

    user = db.get(User, owner_id)
    assert user is not None
    db.delete(user)
    db.commit()

    assert db.scalar(select(LLMCall.id)) is None


def test_deleting_a_conversation_keeps_the_usage_row(client: TestClient, db: Session) -> None:
    _, owner_id = register(client, "conv@example.com")
    dataset = Dataset(
        owner_id=owner_id,
        name="d",
        original_filename="d.csv",
        storage_path="d.csv",
        file_format="csv",
        file_size_bytes=1,
        row_count=1,
        column_count=1,
    )
    db.add(dataset)
    db.commit()
    conversation = Conversation(owner_id=owner_id, dataset_id=dataset.id, title="t")
    db.add(conversation)
    db.commit()
    row = add_call(db, owner_id, conversation_id=conversation.id)

    db.delete(conversation)
    db.commit()
    db.expire_all()

    kept = db.get(LLMCall, row.id)
    assert kept is not None and kept.conversation_id is None


def test_successful_provider_test_records_usage_and_returns_cost(
    client: TestClient, fake: FakeClient, db: Session
) -> None:
    headers, owner_id = register(client, "ptest@example.com")

    body = client.post(TEST_URL, json=inline(), headers=headers).json()

    assert body["ok"] is True
    assert body["usage"] == {
        "prompt_tokens": 100,
        "completion_tokens": 20,
        "total_tokens": 120,
        "estimated": False,
    }
    assert body["cost"]["source"] == "catalog"
    assert body["cost"]["amount_usd"] == pytest.approx(100 * 1.5e-07 + 20 * 6e-07, abs=1e-8)
    row = db.scalars(select(LLMCall).where(LLMCall.owner_id == owner_id)).one()
    assert row.purpose == "provider_test" and row.provider == "openai"
    assert row.model == "gpt-4o-mini" and row.total_tokens == 120
    assert row.cost_usd == pytest.approx(body["cost"]["amount_usd"])
    assert row.latency_ms is not None and row.status == "success"


def test_provider_test_usage_shows_up_in_the_summary(client: TestClient, fake: FakeClient) -> None:
    headers, _ = register(client, "flow@example.com")
    client.post(TEST_URL, json=inline(), headers=headers)
    client.post(TEST_URL, json=inline(), headers=headers)

    totals = client.get(SUMMARY_URL, headers=headers).json()["totals"]

    assert totals["calls"] == 2 and totals["total_tokens"] == 240


def test_local_models_are_recorded_as_free(
    client: TestClient, fake: FakeClient, db: Session
) -> None:
    headers, owner_id = register(client, "local@example.com")

    body = client.post(
        TEST_URL, json={"provider": "ollama", "model": "my-tune"}, headers=headers
    ).json()

    assert body["cost"] == {"amount_usd": 0.0, "source": "local"}
    assert db.scalars(select(LLMCall).where(LLMCall.owner_id == owner_id)).one().cost_usd == 0.0


def test_unknown_prices_are_recorded_as_unknown_not_zero(
    client: TestClient, fake: FakeClient, db: Session
) -> None:
    headers, owner_id = register(client, "unknown@example.com")

    body = client.post(
        TEST_URL, json=inline(provider="groq", model="brand-new-model"), headers=headers
    ).json()

    assert body["cost"] == {"amount_usd": None, "source": "unknown"}
    row = db.scalars(select(LLMCall).where(LLMCall.owner_id == owner_id)).one()
    assert row.cost_usd is None and row.cost_source == "unknown"


def test_failed_provider_tests_record_nothing(
    client: TestClient, fake: FakeClient, db: Session
) -> None:
    fake.error = LLMAuthenticationError(status_code=401)
    headers, owner_id = register(client, "failed@example.com")

    body = client.post(TEST_URL, json=inline(), headers=headers).json()

    assert body["ok"] is False and body["usage"] is None and body["cost"] is None
    assert db.scalars(select(LLMCall).where(LLMCall.owner_id == owner_id)).all() == []


def test_a_storage_failure_never_breaks_the_provider_test(
    client: TestClient,
    fake: FakeClient,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    def explode(*args: Any, **kwargs: Any) -> None:
        raise SQLAlchemyError("disk full")

    monkeypatch.setattr(providers_module, "record_llm_call", explode)
    headers, _ = register(client, "storagefail@example.com")

    with caplog.at_level(logging.WARNING):
        response = client.post(TEST_URL, json=inline(), headers=headers)

    assert response.status_code == 200 and response.json()["ok"] is True
    assert "Could not record provider test usage" in caplog.text


def test_estimated_usage_from_the_real_adapter_is_flagged_end_to_end(
    client: TestClient, browser_mode: None, monkeypatch: pytest.MonkeyPatch, db: Session
) -> None:
    from types import SimpleNamespace

    async def no_usage(**kwargs: Any) -> Any:
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="ok"), finish_reason="stop")],
            usage=None,
            model="m",
        )

    monkeypatch.setattr(litellm, "acompletion", no_usage)
    headers, owner_id = register(client, "estimated@example.com")

    body = client.post(
        TEST_URL, json=inline(provider="groq", model="llama-x"), headers=headers
    ).json()

    assert body["usage"]["estimated"] is True and body["usage"]["total_tokens"] > 0
    row = db.scalars(select(LLMCall).where(LLMCall.owner_id == owner_id)).one()
    assert row.tokens_estimated is True


def test_recorded_rows_and_logs_never_contain_the_api_key(
    client: TestClient, fake: FakeClient, db: Session, caplog: pytest.LogCaptureFixture
) -> None:
    headers, _ = register(client, "nosecret@example.com")

    with caplog.at_level(logging.DEBUG):
        response = client.post(TEST_URL, json=inline(), headers=headers)

    dump = " ".join(
        str(value) for row in db.execute(text("SELECT * FROM llm_calls")) for value in row
    )
    assert API_KEY not in dump and API_KEY not in response.text and API_KEY not in caplog.text


def test_migration_0004_creates_and_drops_the_usage_table(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path = tmp_path / "migrate.db"
    backend_dir = Path(__file__).resolve().parents[1]
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path}")
    get_settings.cache_clear()
    try:
        config = Config()
        config.set_main_option("script_location", str(backend_dir / "migrations"))

        command.upgrade(config, "head")
        engine = create_engine(f"sqlite:///{db_path}")
        try:
            inspector = inspect(engine)
            columns = {column["name"] for column in inspector.get_columns("llm_calls")}
            indexes = {index["name"] for index in inspector.get_indexes("llm_calls")}
            foreign_keys = {fk["referred_table"] for fk in inspector.get_foreign_keys("llm_calls")}
        finally:
            engine.dispose()
        assert {"prompt_tokens", "completion_tokens", "cost_usd", "tokens_estimated"} <= columns
        assert {"ix_llm_calls_owner_id_created_at", "ix_llm_calls_conversation_id"} <= indexes
        assert foreign_keys == {"users", "conversations"}

        command.downgrade(config, "0003_dataset_annotations")
        engine = create_engine(f"sqlite:///{db_path}")
        try:
            assert "llm_calls" not in inspect(engine).get_table_names()
        finally:
            engine.dispose()
    finally:
        get_settings.cache_clear()


def test_summary_endpoint_lists_the_days_with_calls(client: TestClient, db: Session) -> None:
    headers, owner_id = register(client, "days@example.com")
    _, other_id = register(client, "other-days@example.com")
    for when in (datetime(2026, 1, 5, 9, tzinfo=UTC), datetime(2026, 1, 3, 23, tzinfo=UTC)):
        for owner in (owner_id, owner_id, other_id):
            add_call(db, owner).created_at = when
    db.commit()

    days = client.get(SUMMARY_URL, headers=headers).json()["days"]

    assert [(d["date"], d["calls"], d["total_tokens"]) for d in days] == [
        ("2026-01-03", 2, 30),
        ("2026-01-05", 2, 30),
    ]
