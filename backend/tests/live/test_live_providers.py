import os
import uuid
from dataclasses import dataclass

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.llm import (
    CompletionRequest,
    LiteLLMClient,
    LLMAuthenticationError,
    LLMModelNotFoundError,
    Message,
    RetryingLLMClient,
    build_llm_config,
)
from app.main import app

pytestmark = pytest.mark.live

PROMPT = "Reply with the single word: ok"
MAX_TOKENS = 64
UNKNOWN_MODEL = "openanalyst-model-that-does-not-exist"

DEFAULT_MODELS = {
    "openai": "gpt-4o-mini",
    "anthropic": "claude-haiku-4-5",
    "gemini": "gemini-2.5-flash",
    "mistral": "mistral-small-latest",
    "groq": "llama-3.1-8b-instant",
    "openrouter": "openai/gpt-4o-mini",
}
HOSTED = list(DEFAULT_MODELS)
LOCAL = ["ollama", "openai_compatible"]


@dataclass(frozen=True)
class LiveTarget:
    provider: str
    model: str
    api_key: str | None
    api_base: str | None

    @property
    def keyed(self) -> bool:
        return self.api_key is not None

    def config(self, **overrides: object):
        values: dict[str, object] = {
            "api_key": self.api_key,
            "api_base": self.api_base,
            "timeout_seconds": 60,
        }
        values.update(overrides)
        return build_llm_config(self.provider, str(values.pop("model", self.model)), **values)


def env(provider: str, field: str) -> str | None:
    value = os.environ.get(f"LIVE_{provider.upper()}_{field}", "").strip()
    return value or None


def target_for(provider: str) -> LiveTarget:
    if os.environ.get("RUN_LIVE_LLM_TESTS") != "1":
        pytest.skip("live provider tests are opt-in: set RUN_LIVE_LLM_TESTS=1")
    api_key = env(provider, "API_KEY")
    api_base = env(provider, "BASE_URL")
    model = env(provider, "MODEL") or DEFAULT_MODELS.get(provider)
    if provider in HOSTED and api_key is None:
        pytest.skip(f"set LIVE_{provider.upper()}_API_KEY to run the live {provider} tests")
    if provider == "ollama" and model is None:
        pytest.skip("set LIVE_OLLAMA_MODEL (and optionally LIVE_OLLAMA_BASE_URL)")
    if provider == "openai_compatible" and (model is None or api_base is None):
        pytest.skip("set LIVE_OPENAI_COMPATIBLE_BASE_URL and LIVE_OPENAI_COMPATIBLE_MODEL")
    assert model is not None
    return LiveTarget(provider, model, api_key, api_base)


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def request(config, max_tokens: int = MAX_TOKENS) -> CompletionRequest:
    return CompletionRequest(
        config=config,
        messages=[Message(role="user", content=PROMPT)],
        max_tokens=max_tokens,
        max_retries=1,
    )


@pytest.mark.anyio
@pytest.mark.parametrize("provider", HOSTED + LOCAL)
async def test_live_completion_returns_text_and_token_usage(provider: str) -> None:
    target = target_for(provider)

    response = await RetryingLLMClient(LiteLLMClient()).complete(request(target.config()))

    assert response.content.strip() or response.finish_reason == "length"
    assert response.usage.total_tokens > 0
    assert response.model


@pytest.mark.anyio
@pytest.mark.parametrize("provider", HOSTED + LOCAL)
async def test_live_streaming_yields_text_and_usage(provider: str) -> None:
    target = target_for(provider)
    client = RetryingLLMClient(LiteLLMClient())

    chunks = [chunk async for chunk in client.stream(request(target.config()))]

    text = "".join(chunk.delta for chunk in chunks)
    assert text.strip() or any(chunk.finish_reason == "length" for chunk in chunks)
    usages = [chunk.usage for chunk in chunks if chunk.usage is not None]
    assert usages and usages[-1].total_tokens > 0


@pytest.mark.anyio
@pytest.mark.parametrize("provider", HOSTED)
async def test_live_a_wrong_key_is_a_clear_authentication_error(provider: str) -> None:
    target = target_for(provider)
    wrong_key = f"invalid-{uuid.uuid4().hex}{uuid.uuid4().hex}"
    config = target.config(api_key=wrong_key)

    with pytest.raises(LLMAuthenticationError) as caught:
        await LiteLLMClient().complete(request(config))

    assert caught.value.message == "The provider rejected the API key"
    assert wrong_key not in str(caught.value)
    assert wrong_key not in (caught.value.detail or "")
    assert wrong_key not in repr(caught.value)


@pytest.mark.anyio
@pytest.mark.parametrize("provider", HOSTED + LOCAL)
async def test_live_an_unknown_model_is_a_clear_model_not_found_error(provider: str) -> None:
    target = target_for(provider)

    with pytest.raises(LLMModelNotFoundError):
        await LiteLLMClient().complete(request(target.config(model=UNKNOWN_MODEL)))


@pytest.mark.parametrize("provider", HOSTED + LOCAL)
def test_live_the_connection_test_endpoint_reports_success(
    provider: str, client: TestClient
) -> None:
    target = target_for(provider)
    app.dependency_overrides[get_settings] = lambda: Settings(
        _env_file=None, key_storage_mode="browser"
    )
    registered = client.post(
        "/api/v1/auth/register",
        json={"email": f"live-{provider}@example.com", "password": "a-strong-password"},
    )
    headers = {"Authorization": f"Bearer {registered.json()['access_token']}"}
    body: dict[str, object] = {"provider": provider, "model": target.model}
    if target.api_key:
        body["api_key"] = target.api_key
    if target.api_base:
        body["api_base"] = target.api_base

    response = client.post("/api/v1/providers/test", json=body, headers=headers)

    assert response.status_code == 200, response.text
    assert response.json()["ok"] is True, response.text
    assert response.json()["usage"]["total_tokens"] > 0
    if target.api_key:
        assert target.api_key not in response.text
