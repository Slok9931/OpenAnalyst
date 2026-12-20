import json
from collections.abc import Iterator
from typing import Any

import litellm
import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.encryption import EnvelopeEncryptor, generate_encryption_key
from app.llm import (
    PROVIDERS,
    CompletionRequest,
    LiteLLMClient,
    LLMError,
    Message,
    RetryingLLMClient,
    build_llm_config,
)
from app.llm.key_store import create_provider_config
from app.main import app
from app.models import LLMCall

CONFIG_FILE = json.dumps(
    {
        "openai": {"model": "gpt-4o-mini", "api_key": "sk-proj-switchOpenAI1234567890abcdef"},
        "anthropic": {
            "model": "claude-sonnet-4-5",
            "api_key": "sk-ant-api03-switchAnthropic1234567890",
        },
        "gemini": {"model": "gemini-2.5-flash", "api_key": "AIzaSySwitchGemini1234567890abcdefgh"},
        "mistral": {
            "model": "mistral-small-latest",
            "api_key": "switchMistralKey1234567890abcdefgh",
        },
        "groq": {"model": "llama-3.1-8b-instant", "api_key": "gsk_switchGroq1234567890abcdefghij"},
        "openrouter": {
            "model": "openai/gpt-4o-mini",
            "api_key": "sk-or-v1-switchOpenRouter1234567890abcd",
        },
        "ollama": {"model": "llama3.1", "api_base": "http://gpu-box:11434"},
        "openai_compatible": {"model": "qwen2.5-7b", "api_base": "http://localhost:1234/v1"},
    }
)
CONFIGS: dict[str, dict[str, str]] = json.loads(CONFIG_FILE)

EXPECTED_ROUTING = {
    "openai": ("openai/gpt-4o-mini", None),
    "anthropic": ("anthropic/claude-sonnet-4-5", None),
    "gemini": ("gemini/gemini-2.5-flash", None),
    "mistral": ("mistral/mistral-small-latest", None),
    "groq": ("groq/llama-3.1-8b-instant", None),
    "openrouter": ("openrouter/openai/gpt-4o-mini", None),
    "ollama": ("ollama_chat/llama3.1", "http://gpu-box:11434"),
    "openai_compatible": ("openai/qwen2.5-7b", "http://localhost:1234/v1"),
}


class Answer(BaseModel):
    value: int


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


class Recorder:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []


@pytest.fixture
def provider_calls(monkeypatch: pytest.MonkeyPatch) -> Recorder:
    recorder = Recorder()
    real = litellm.acompletion

    async def fake(**kwargs: Any) -> Any:
        recorder.calls.append(kwargs)
        return await real(**kwargs, mock_response='{"value": 7}')

    monkeypatch.setattr(litellm, "acompletion", fake)
    return recorder


def request_from_config(provider: str) -> CompletionRequest:
    row = CONFIGS[provider]
    config = build_llm_config(
        provider, row["model"], api_key=row.get("api_key"), api_base=row.get("api_base")
    )
    return CompletionRequest(config=config, messages=[Message(role="user", content="ping")])


def test_every_registered_provider_has_a_config_row_and_a_routing_expectation() -> None:
    assert set(CONFIGS) == set(PROVIDERS) == set(EXPECTED_ROUTING)


@pytest.mark.anyio
@pytest.mark.parametrize("provider", list(CONFIGS))
async def test_complete_structured_and_stream_work_for_every_provider_from_config_alone(
    provider: str, provider_calls: Recorder
) -> None:
    client = RetryingLLMClient(LiteLLMClient())
    request = request_from_config(provider)

    plain = await client.complete(request)
    structured = await client.complete_structured(request, Answer)
    streamed = [chunk async for chunk in client.stream(request)]

    assert plain.content == '{"value": 7}'
    assert structured.parsed == Answer(value=7)
    assert "".join(chunk.delta for chunk in streamed) == '{"value": 7}'
    model, base = EXPECTED_ROUTING[provider]
    assert len(provider_calls.calls) == 3
    for call in provider_calls.calls:
        assert call["model"] == model
        assert call.get("api_base") == base
        assert call.get("api_key") == CONFIGS[provider].get("api_key", call.get("api_key"))
    assert provider_calls.calls[1]["response_format"] is Answer
    assert provider_calls.calls[2]["stream"] is True


@pytest.mark.parametrize("provider", ["ollama", "openai_compatible"])
def test_keyless_providers_never_borrow_an_environment_key(
    provider: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-operator-key-that-must-not-leak-123456")

    request = request_from_config(provider)

    assert request.config.api_key is None or (
        request.config.api_key.get_secret_value() == "not-needed"
    )


@pytest.fixture
def browser_mode() -> Iterator[None]:
    settings = Settings(_env_file=None, key_storage_mode="browser")
    app.dependency_overrides[get_settings] = lambda: settings
    yield
    app.dependency_overrides.pop(get_settings, None)


def register(client: TestClient, email: str) -> tuple[dict[str, str], str]:
    response = client.post(
        "/api/v1/auth/register", json={"email": email, "password": "a-strong-password"}
    )
    headers = {"Authorization": f"Bearer {response.json()['access_token']}"}
    return headers, client.get("/api/v1/auth/me", headers=headers).json()["id"]


@pytest.mark.parametrize("provider", list(CONFIGS))
def test_the_connection_test_endpoint_works_for_every_provider_from_config_alone(
    provider: str, client: TestClient, browser_mode: None, provider_calls: Recorder
) -> None:
    headers, _ = register(client, f"switch-{provider}@example.com")
    row = CONFIGS[provider]
    body = {
        "provider": provider,
        "model": row["model"],
        **{k: v for k, v in row.items() if k != "model"},
    }

    response = client.post("/api/v1/providers/test", json=body, headers=headers)

    assert response.status_code == 200, response.text
    result = response.json()
    assert result["ok"] is True and result["provider"] == provider
    assert result["usage"]["total_tokens"] > 0
    assert provider_calls.calls[0]["model"] == EXPECTED_ROUTING[provider][0]
    if provider == "ollama":
        assert result["cost"]["source"] in ("local", "catalog")
    if provider == "openai_compatible":
        assert result["cost"]["source"] == "unknown"


@pytest.mark.parametrize("provider", list(CONFIGS))
def test_saved_server_side_configs_work_for_every_provider_from_config_alone(
    provider: str, client: TestClient, provider_calls: Recorder
) -> None:
    master_key = generate_encryption_key()
    settings = Settings(_env_file=None, key_storage_mode="server", encryption_key=master_key)
    app.dependency_overrides[get_settings] = lambda: settings
    headers, owner_id = register(client, f"saved-{provider}@example.com")
    row = CONFIGS[provider]
    session: Session = next(app.dependency_overrides[get_db]())
    from uuid import UUID

    saved = create_provider_config(
        session,
        EnvelopeEncryptor.from_encoded(master_key),
        owner_id=UUID(owner_id),
        provider=provider,
        name="saved",
        model=row["model"],
        api_key=row.get("api_key"),
        base_url=row.get("api_base"),
    )

    response = client.post(
        "/api/v1/providers/test", json={"config_id": str(saved.id)}, headers=headers
    )

    assert response.json()["ok"] is True, response.text
    call = provider_calls.calls[0]
    assert call["model"] == EXPECTED_ROUTING[provider][0]
    assert call.get("api_base") == EXPECTED_ROUTING[provider][1]
    if "api_key" in row:
        assert call["api_key"] == row["api_key"]
    recorded = session.scalars(select(LLMCall).where(LLMCall.provider == provider)).all()
    assert len(recorded) == 1


def test_an_unconfigured_or_misspelled_provider_fails_with_a_clear_message() -> None:
    with pytest.raises(LLMError) as caught:
        build_llm_config("opnai", "gpt-4o-mini", api_key="k")

    assert "openai" in caught.value.message
