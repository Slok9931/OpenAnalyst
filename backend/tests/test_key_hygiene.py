import io
import json
import logging
import traceback
from collections.abc import Iterator
from typing import Any

import litellm
import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.encryption import generate_encryption_key
from app.core.logging_config import JsonRedactingFormatter
from app.llm import (
    CompletionRequest,
    LiteLLMClient,
    LLMAuthenticationError,
    LLMError,
    Message,
    RetryingLLMClient,
    RetryPolicy,
    build_llm_config,
)
from app.main import app
from tests.support.fake_openai_server import FakeOpenAIServer, Reply

KEYS = {
    "openai": "sk-proj-hygieneOpenAIKey1234567890abcdefXYZ",
    "anthropic": "sk-ant-api03-hygieneAnthropicKey1234567890XYZ",
    "gemini": "AIzaSyHygieneGeminiKey1234567890abcdefgh",
    "mistral": "hygieneMistralKey1234567890abcdefghijkl",
    "groq": "gsk_hygieneGroqKey1234567890abcdefghij",
    "openrouter": "sk-or-v1-hygieneOpenRouterKey1234567890abcd",
    "ollama": "ollama-hygiene-token-1234567890abcdef",
    "openai_compatible": "custom-hygiene-token-1234567890abcdef",
}
MODELS = {provider: "some-model" for provider in KEYS}
BASES = {"ollama": "http://gpu-box:11434", "openai_compatible": "http://localhost:1234/v1"}

LEAK_TEMPLATES = [
    "Incorrect API key provided: {key}.",
    '{{"error": {{"message": "Invalid key", "api_key": "{key}"}}}}',
    "401 Unauthorized. Authorization: Bearer {key}",
    "Request failed for https://api.example.test/v1/chat?key={key}&alt=sse",
    "x-api-key={key} rejected",
    "'api_key': '{key}'",
]

CLASS_NAMES = ["AuthenticationError", "BadRequestError", "RateLimitError", "InternalServerError"]


class Answer(BaseModel):
    value: int


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def build_request(provider: str) -> CompletionRequest:
    config = build_llm_config(
        provider, MODELS[provider], api_key=KEYS[provider], api_base=BASES.get(provider)
    )
    return CompletionRequest(config=config, messages=[Message(role="user", content="ping")])


def raising(template: str, key: str, class_name: str) -> Any:
    error_class = getattr(litellm, class_name)

    async def fail(**kwargs: Any) -> Any:
        raise error_class(message=template.format(key=key), llm_provider="test", model="m")

    return fail


def everything_about(error: BaseException) -> str:
    parts = [
        str(error),
        repr(error),
        str(error.args),
        str(getattr(error, "detail", "")),
        str(getattr(error, "message", "")),
        "".join(traceback.format_exception(error)),
    ]
    chained = error.__cause__ or error.__context__
    while chained is not None:
        parts.append(f"{chained!r} {chained}")
        chained = chained.__cause__ or chained.__context__
    return "\n".join(parts)


@pytest.mark.anyio
@pytest.mark.parametrize("provider", list(KEYS))
@pytest.mark.parametrize("template", LEAK_TEMPLATES)
@pytest.mark.parametrize("class_name", CLASS_NAMES)
async def test_no_failure_path_exposes_the_key_to_callers(
    provider: str, template: str, class_name: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    key = KEYS[provider]
    monkeypatch.setattr(litellm, "acompletion", raising(template, key, class_name))
    client = RetryingLLMClient(LiteLLMClient(), RetryPolicy(max_retries=1, base_delay_seconds=0.0))
    request = build_request(provider)

    async def run_stream() -> None:
        async for _ in client.stream(request):
            pass

    for attempt in (
        client.complete(request),
        client.complete_structured(request, Answer),
        run_stream(),
    ):
        with pytest.raises(LLMError) as caught:
            await attempt
        assert key not in everything_about(caught.value)


@pytest.mark.anyio
@pytest.mark.parametrize("provider", list(KEYS))
async def test_a_bad_key_gives_the_same_clear_message_for_every_provider(
    provider: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    key = KEYS[provider]
    monkeypatch.setattr(
        litellm,
        "acompletion",
        raising("Incorrect API key provided: {key}", key, "AuthenticationError"),
    )

    with pytest.raises(LLMAuthenticationError) as caught:
        await LiteLLMClient().complete(build_request(provider))

    assert caught.value.message == "The provider rejected the API key"
    assert caught.value.status_code == 401
    assert "[REDACTED]" in (caught.value.detail or "")


@pytest.fixture
def browser_mode() -> Iterator[None]:
    settings = Settings(_env_file=None, key_storage_mode="browser")
    app.dependency_overrides[get_settings] = lambda: settings
    yield
    app.dependency_overrides.pop(get_settings, None)


def register(client: TestClient, email: str) -> dict[str, str]:
    response = client.post(
        "/api/v1/auth/register", json={"email": email, "password": "a-strong-password"}
    )
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def all_database_text(session: Session) -> str:
    tables = ("provider_configs", "llm_calls", "users")
    return " ".join(
        str(value)
        for table in tables
        for row in session.execute(text(f"SELECT * FROM {table}"))
        for value in row
    )


@pytest.mark.parametrize("provider", list(KEYS))
@pytest.mark.parametrize("template", LEAK_TEMPLATES[:3])
def test_the_connection_test_never_leaks_the_key_in_responses_logs_or_the_database(
    provider: str,
    template: str,
    client: TestClient,
    browser_mode: None,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    key = KEYS[provider]
    monkeypatch.setattr(litellm, "acompletion", raising(template, key, "AuthenticationError"))
    headers = register(client, f"hygiene-{provider}@example.com")
    body: dict[str, Any] = {"provider": provider, "model": MODELS[provider], "api_key": key}
    if provider in BASES:
        body["api_base"] = BASES[provider]

    with caplog.at_level(logging.DEBUG):
        response = client.post("/api/v1/providers/test", json=body, headers=headers)

    assert response.status_code == 200
    result = response.json()
    assert result["ok"] is False and result["error"]["code"] == "invalid_api_key"
    assert key not in response.text
    assert key not in caplog.text
    session = next(app.dependency_overrides[get_db]())
    assert key not in all_database_text(session)


@pytest.mark.parametrize("provider", list(KEYS))
def test_saving_and_listing_a_key_never_returns_or_logs_it(
    provider: str, client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    key = KEYS[provider]
    settings = Settings(
        _env_file=None, key_storage_mode="server", encryption_key=generate_encryption_key()
    )
    app.dependency_overrides[get_settings] = lambda: settings
    headers = register(client, f"saved-hygiene-{provider}@example.com")
    body: dict[str, Any] = {
        "provider": provider,
        "name": "main",
        "model": MODELS[provider],
        "api_key": key,
    }
    if provider in BASES:
        body["base_url"] = BASES[provider]

    with caplog.at_level(logging.DEBUG):
        created = client.post("/api/v1/providers/configs", json=body, headers=headers)
        listed = client.get("/api/v1/providers/configs", headers=headers)
        config_id = created.json()["id"]
        deleted = client.delete(f"/api/v1/providers/configs/{config_id}", headers=headers)

    assert created.status_code == 201 and deleted.status_code == 204
    for response in (created, listed):
        assert key not in response.text
    assert key not in caplog.text


def test_a_rejected_request_body_does_not_echo_the_key_back(
    client: TestClient, browser_mode: None
) -> None:
    key = KEYS["openai"]
    headers = register(client, "echo-hygiene@example.com")

    response = client.post(
        "/api/v1/providers/test",
        json={"provider": "openai", "model": "gpt-4o-mini", "api_key": key, "surprise": True},
        headers=headers,
    )

    assert response.status_code == 422
    assert key not in response.text


def test_the_startup_check_and_settings_never_print_encryption_keys() -> None:
    bad = "not-a-valid-key-but-looks-secret-1234567890"
    settings = Settings(_env_file=None, encryption_key=bad)

    assert bad not in repr(settings)
    assert bad not in str(settings.model_dump())


@pytest.mark.anyio
async def test_even_debug_level_library_logging_is_redacted_on_a_real_http_call() -> None:
    key = KEYS["openai_compatible"]
    server = FakeOpenAIServer().start()
    server.default = Reply.error(401, f"Incorrect API key provided: {key}", "invalid_api_key")
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonRedactingFormatter())
    root = logging.getLogger()
    previous_level = root.level
    root.addHandler(handler)
    root.setLevel(logging.DEBUG)
    watched = [logging.getLogger(name) for name in ("LiteLLM", "openai", "httpx", "httpcore")]
    previous_levels = [logger.level for logger in watched]
    for logger in watched:
        logger.setLevel(logging.DEBUG)
    try:
        config = build_llm_config(
            "openai_compatible", "m", api_key=key, api_base=server.base_url, timeout_seconds=5
        )
        request = CompletionRequest(config=config, messages=[Message(role="user", content="hi")])
        with pytest.raises(LLMAuthenticationError):
            await RetryingLLMClient(LiteLLMClient()).complete(request)
    finally:
        root.removeHandler(handler)
        root.setLevel(previous_level)
        for logger, level in zip(watched, previous_levels, strict=True):
            logger.setLevel(level)
        server.stop()

    output = stream.getvalue()
    assert output
    assert key not in output
    for line in output.splitlines():
        assert key not in json.dumps(json.loads(line))


def test_logging_user_supplied_context_through_the_formatter_redacts_keys() -> None:
    key = KEYS["groq"]
    record = logging.LogRecord("t", logging.INFO, __file__, 1, "call failed", (), None)
    record.__dict__["api_key"] = key
    record.__dict__["request"] = {"headers": {"Authorization": f"Bearer {key}"}}

    output = JsonRedactingFormatter().format(record)

    assert key not in output


@pytest.mark.anyio
@pytest.mark.parametrize("provider", list(KEYS))
async def test_failures_carry_no_exception_chain_that_could_hold_the_key(
    provider: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    key = KEYS[provider]
    monkeypatch.setattr(
        litellm,
        "acompletion",
        raising("Incorrect API key provided: {key}", key, "AuthenticationError"),
    )
    client = LiteLLMClient()
    request = build_request(provider)

    async def run_stream() -> None:
        async for _ in client.stream(request):
            pass

    for attempt in (
        client.complete(request),
        client.complete_structured(request, Answer),
        run_stream(),
    ):
        with pytest.raises(LLMError) as caught:
            await attempt
        assert caught.value.__cause__ is None
        assert caught.value.__context__ is None
        assert caught.value.__suppress_context__ is True
