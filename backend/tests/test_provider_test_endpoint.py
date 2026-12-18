import logging
from collections.abc import AsyncIterator, Iterator
from typing import Any, TypeVar
from uuid import UUID, uuid4

import litellm
import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.api.v1.providers import TEST_MAX_TOKENS, TEST_TIMEOUT_SECONDS
from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.encryption import EnvelopeEncryptor, generate_encryption_key
from app.llm import (
    CompletionRequest,
    CompletionResponse,
    LLMAuthenticationError,
    LLMConnectionError,
    LLMError,
    LLMModelNotFoundError,
    LLMQuotaExceededError,
    LLMRateLimitError,
    LLMServiceError,
    LLMTimeoutError,
    StreamChunk,
    StructuredResponse,
)
from app.llm.factory import get_llm_client
from app.llm.key_store import create_provider_config
from app.main import app

T = TypeVar("T", bound=BaseModel)

URL = "/api/v1/providers/test"
API_KEY = "gsk_endpointTestKey1234567890abcdefXYZ"


class FakeClient:
    def __init__(self, error: LLMError | None = None) -> None:
        self.error = error
        self.requests: list[CompletionRequest] = []

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        self.requests.append(request)
        if self.error is not None:
            raise self.error
        return CompletionResponse(content="ok", model="reported-by-provider")

    async def complete_structured(
        self, request: CompletionRequest, schema: type[T]
    ) -> StructuredResponse[T]:
        raise NotImplementedError

    def stream(self, request: CompletionRequest) -> AsyncIterator[StreamChunk]:
        raise NotImplementedError


@pytest.fixture
def fake(client: TestClient) -> FakeClient:
    instance = FakeClient()
    app.dependency_overrides[get_llm_client] = lambda: instance
    return instance


@pytest.fixture
def browser_mode() -> Iterator[Settings]:
    settings = Settings(_env_file=None, key_storage_mode="browser")
    app.dependency_overrides[get_settings] = lambda: settings
    yield settings
    app.dependency_overrides.pop(get_settings, None)


@pytest.fixture
def master_key() -> str:
    return generate_encryption_key()


@pytest.fixture
def server_mode(master_key: str) -> Iterator[Settings]:
    settings = Settings(_env_file=None, key_storage_mode="server", encryption_key=master_key)
    app.dependency_overrides[get_settings] = lambda: settings
    yield settings
    app.dependency_overrides.pop(get_settings, None)


def register(client: TestClient, email: str) -> tuple[dict[str, str], UUID]:
    response = client.post(
        "/api/v1/auth/register", json={"email": email, "password": "a-strong-password"}
    )
    headers = {"Authorization": f"Bearer {response.json()['access_token']}"}
    return headers, UUID(client.get("/api/v1/auth/me", headers=headers).json()["id"])


def inline(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {"provider": "groq", "model": "llama-3.1-8b", "api_key": API_KEY}
    body.update(overrides)
    return body


def test_requires_authentication(client: TestClient, fake: FakeClient) -> None:
    assert client.post(URL, json=inline()).status_code == 401
    assert fake.requests == []


def test_successful_test_reports_ok_and_latency(
    client: TestClient, browser_mode: Settings, fake: FakeClient
) -> None:
    headers, _ = register(client, "ok@example.com")

    response = client.post(URL, json=inline(), headers=headers)

    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is True
    assert body["provider"] == "groq"
    assert body["model"] == "llama-3.1-8b"
    assert body["error"] is None
    assert isinstance(body["latency_ms"], int) and body["latency_ms"] >= 0
    assert API_KEY not in response.text


def test_the_call_is_tiny_bounded_and_uses_the_submitted_key(
    client: TestClient, browser_mode: Settings, fake: FakeClient
) -> None:
    headers, _ = register(client, "tiny@example.com")

    client.post(URL, json=inline(), headers=headers)

    sent = fake.requests[0]
    assert len(sent.messages) == 1
    assert sent.max_tokens == TEST_MAX_TOKENS <= 32
    assert sent.config.timeout_seconds == TEST_TIMEOUT_SECONDS
    assert sent.config.model == "groq/llama-3.1-8b"
    assert sent.config.api_key is not None
    assert sent.config.api_key.get_secret_value() == API_KEY


def test_shorter_configured_timeouts_are_never_extended(
    client: TestClient, browser_mode: Settings, fake: FakeClient
) -> None:
    headers, _ = register(client, "timeout@example.com")

    client.post(URL, json=inline(), headers=headers)

    assert fake.requests[0].config.timeout_seconds <= TEST_TIMEOUT_SECONDS


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (LLMAuthenticationError(status_code=401), "invalid_api_key"),
        (LLMQuotaExceededError(status_code=429), "quota_exceeded"),
        (LLMRateLimitError(status_code=429), "rate_limited"),
        (LLMModelNotFoundError(status_code=404), "model_not_found"),
        (LLMTimeoutError(status_code=408), "timeout"),
        (LLMConnectionError(), "network_error"),
        (LLMServiceError(status_code=503), "provider_error"),
        (LLMError(), "unknown_error"),
    ],
)
def test_provider_failures_return_friendly_structured_errors(
    client: TestClient,
    browser_mode: Settings,
    fake: FakeClient,
    error: LLMError,
    code: str,
) -> None:
    fake.error = error
    headers, _ = register(client, "errors@example.com")

    response = client.post(URL, json=inline(), headers=headers)

    assert response.status_code == 200
    body = response.json()
    assert body["ok"] is False
    assert body["error"]["code"] == code
    assert body["error"]["status_code"] == error.status_code
    assert "Groq" in body["error"]["message"]
    assert "Traceback" not in response.text


def test_hosted_providers_include_the_scrubbed_provider_detail(
    client: TestClient, browser_mode: Settings, fake: FakeClient
) -> None:
    fake.error = LLMModelNotFoundError(detail="NotFoundError: model gone", status_code=404)
    headers, _ = register(client, "detail@example.com")

    body = client.post(URL, json=inline(), headers=headers).json()

    assert body["error"]["detail"] == "NotFoundError: model gone"


@pytest.mark.parametrize(
    "provider", [{"provider": "openai_compatible", "api_base": "http://10.0.0.5:8080/v1"}]
)
def test_custom_base_url_providers_never_echo_response_details(
    client: TestClient, browser_mode: Settings, fake: FakeClient, provider: dict[str, Any]
) -> None:
    fake.error = LLMServiceError(detail="InternalServerError: internal-admin-panel-html")
    headers, _ = register(client, "ssrf@example.com")

    response = client.post(URL, json=inline(api_key=None, **provider), headers=headers)

    assert response.status_code == 200
    assert response.json()["error"]["detail"] is None
    assert "internal-admin-panel" not in response.text


@pytest.mark.parametrize(
    ("body", "status"),
    [
        (inline(api_key=None), 422),
        (inline(provider="skynet"), 422),
        (inline(model="   "), 422),
        (inline(api_base="https://example.test/v1"), 422),
        ({"provider": "openai_compatible", "model": "m"}, 422),
        ({"provider": "groq"}, 422),
        ({}, 422),
        (inline(surprise=True), 422),
        ({"config_id": str(uuid4()), "provider": "groq"}, 422),
        ({"config_id": "not-a-uuid"}, 422),
    ],
)
def test_invalid_requests_fail_before_any_provider_call(
    client: TestClient,
    browser_mode: Settings,
    fake: FakeClient,
    body: dict[str, Any],
    status: int,
) -> None:
    headers, _ = register(client, "invalid@example.com")

    response = client.post(URL, json=body, headers=headers)

    assert response.status_code == status
    assert fake.requests == []
    assert API_KEY not in response.text


def test_saved_config_is_resolved_and_decrypted_server_side(
    client: TestClient, server_mode: Settings, master_key: str, fake: FakeClient
) -> None:
    headers, owner_id = register(client, "saved@example.com")
    session: Session = next(app.dependency_overrides[get_db]())
    record = create_provider_config(
        session,
        EnvelopeEncryptor.from_encoded(master_key),
        owner_id=owner_id,
        provider="groq",
        name="main",
        model="llama-3.1-8b",
        api_key=API_KEY,
        base_url=None,
    )

    response = client.post(URL, json={"config_id": str(record.id)}, headers=headers)

    assert response.status_code == 200
    assert response.json()["ok"] is True
    assert response.json()["provider"] == "groq"
    assert fake.requests[0].config.api_key is not None
    assert fake.requests[0].config.api_key.get_secret_value() == API_KEY
    assert API_KEY not in response.text


def test_other_users_saved_configs_are_not_found(
    client: TestClient, server_mode: Settings, master_key: str, fake: FakeClient
) -> None:
    _, owner_id = register(client, "cfg-owner@example.com")
    intruder, _ = register(client, "cfg-intruder@example.com")
    session: Session = next(app.dependency_overrides[get_db]())
    record = create_provider_config(
        session,
        EnvelopeEncryptor.from_encoded(master_key),
        owner_id=owner_id,
        provider="groq",
        name="main",
        model="m",
        api_key=API_KEY,
        base_url=None,
    )

    response = client.post(URL, json={"config_id": str(record.id)}, headers=intruder)

    assert response.status_code == 404
    assert fake.requests == []
    assert client.post(URL, json={"config_id": str(uuid4())}, headers=intruder).status_code == 404


def test_saved_configs_are_refused_in_browser_mode(
    client: TestClient, browser_mode: Settings, fake: FakeClient
) -> None:
    headers, _ = register(client, "browser-saved@example.com")

    response = client.post(URL, json={"config_id": str(uuid4())}, headers=headers)

    assert response.status_code == 422
    assert "KEY_STORAGE_MODE=server" in response.json()["error"]["message"]


def test_misconfigured_server_mode_is_reported_without_leaking(
    client: TestClient, fake: FakeClient
) -> None:
    broken = Settings(_env_file=None, key_storage_mode="server")
    app.dependency_overrides[get_settings] = lambda: broken
    headers, _ = register(client, "broken@example.com")

    response = client.post(URL, json=inline(), headers=headers)

    assert response.status_code == 500
    assert API_KEY not in response.text


OPENAI_QUOTA = (
    "OpenAIException - Error code: 429 - {'error': {'message': 'You exceeded your current "
    "quota', 'type': 'insufficient_quota', 'code': 'insufficient_quota'}}"
)


def litellm_error(cls: type[Exception], message: str, **extra: Any) -> Exception:
    return cls(message=message, llm_provider="test", model="m", **extra)


@pytest.mark.parametrize(
    ("provider", "error", "code"),
    [
        ("openai", litellm_error(litellm.RateLimitError, OPENAI_QUOTA), "quota_exceeded"),
        (
            "anthropic",
            litellm_error(litellm.BadRequestError, "Your credit balance is too low"),
            "quota_exceeded",
        ),
        (
            "openrouter",
            litellm_error(litellm.PaymentRequiredError, "Insufficient credits"),
            "quota_exceeded",
        ),
        ("openai", litellm_error(litellm.RateLimitError, "Rate limit reached"), "rate_limited"),
        (
            "gemini",
            litellm_error(litellm.AuthenticationError, "API key not valid"),
            "invalid_api_key",
        ),
        ("mistral", litellm_error(litellm.NotFoundError, "Model not found"), "model_not_found"),
        ("groq", litellm_error(litellm.Timeout, "Request timed out"), "timeout"),
        ("openai", litellm_error(litellm.APIConnectionError, "dns"), "network_error"),
        (
            "openai",
            litellm_error(litellm.InternalServerError, "OpenAIException - Connection error."),
            "network_error",
        ),
        ("groq", litellm_error(litellm.InternalServerError, "bad gateway"), "provider_error"),
    ],
)
def test_hosted_providers_through_the_real_adapter(
    client: TestClient,
    browser_mode: Settings,
    monkeypatch: pytest.MonkeyPatch,
    provider: str,
    error: Exception,
    code: str,
) -> None:
    async def fail(**kwargs: Any) -> Any:
        raise error

    monkeypatch.setattr(litellm, "acompletion", fail)
    headers, _ = register(client, "real-adapter@example.com")

    response = client.post(URL, json=inline(provider=provider), headers=headers)

    assert response.status_code == 200
    assert response.json()["error"]["code"] == code
    assert API_KEY not in response.text


def test_a_real_adapter_success_path(
    client: TestClient, browser_mode: Settings, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = litellm.acompletion
    calls: list[dict[str, Any]] = []

    async def fake_call(**kwargs: Any) -> Any:
        calls.append(kwargs)
        return await real(**kwargs, mock_response="ok")

    monkeypatch.setattr(litellm, "acompletion", fake_call)
    headers, _ = register(client, "real-ok@example.com")

    response = client.post(URL, json=inline(), headers=headers)

    assert response.json()["ok"] is True
    assert calls[0]["max_tokens"] == TEST_MAX_TOKENS
    assert calls[0]["api_key"] == API_KEY


def test_provider_error_echoing_the_key_never_reaches_response_or_logs(
    client: TestClient,
    browser_mode: Settings,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    error = litellm_error(
        litellm.AuthenticationError, f"Incorrect API key provided: {API_KEY}. Bearer {API_KEY}"
    )

    async def fail(**kwargs: Any) -> Any:
        raise error

    monkeypatch.setattr(litellm, "acompletion", fail)
    headers, _ = register(client, "echo@example.com")

    with caplog.at_level(logging.DEBUG):
        response = client.post(URL, json=inline(), headers=headers)

    assert response.json()["error"]["code"] == "invalid_api_key"
    assert API_KEY not in response.text
    assert API_KEY not in caplog.text
    assert "[REDACTED]" in response.json()["error"]["detail"]


def test_failures_are_logged_without_the_key_or_message(
    client: TestClient, browser_mode: Settings, fake: FakeClient, caplog: pytest.LogCaptureFixture
) -> None:
    fake.error = LLMAuthenticationError(status_code=401)
    headers, _ = register(client, "log@example.com")

    with caplog.at_level(logging.INFO):
        client.post(URL, json=inline(), headers=headers)

    records = [r for r in caplog.records if r.getMessage() == "Provider test failed"]
    assert len(records) == 1
    assert records[0].__dict__["code"] == "invalid_api_key"
    assert API_KEY not in caplog.text
