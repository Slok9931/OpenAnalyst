import subprocess
import sys
from typing import Any

import litellm
import pytest
from pydantic import SecretStr

from app.llm import (
    CompletionRequest,
    LiteLLMClient,
    LLMAuthenticationError,
    LLMConfig,
    LLMConnectionError,
    LLMError,
    LLMInvalidRequestError,
    LLMModelNotFoundError,
    LLMQuotaExceededError,
    LLMRateLimitError,
    LLMServiceError,
    LLMTimeoutError,
    Message,
)

KEY = "gsk_classificationKey1234567890abcdef"


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def request() -> CompletionRequest:
    return CompletionRequest(
        config=LLMConfig(model="openai/gpt-4o-mini", api_key=SecretStr(KEY)),
        messages=[Message(role="user", content="hi")],
    )


def raiser(error: Exception) -> Any:
    async def fake(**kwargs: Any) -> Any:
        raise error

    return fake


def provider_error(cls: type[Exception], message: str, **extra: Any) -> Exception:
    return cls(message=message, llm_provider="test", model="m", **extra)


OPENAI_QUOTA = (
    "OpenAIException - Error code: 429 - {'error': {'message': 'You exceeded your current "
    "quota, please check your plan and billing details.', 'type': 'insufficient_quota', "
    "'code': 'insufficient_quota'}}"
)
ANTHROPIC_CREDIT = (
    'AnthropicException - {"type":"error","error":{"type":"invalid_request_error",'
    '"message":"Your credit balance is too low to access the Anthropic API."}}'
)


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (provider_error(litellm.RateLimitError, OPENAI_QUOTA), LLMQuotaExceededError),
        (provider_error(litellm.BadRequestError, ANTHROPIC_CREDIT), LLMQuotaExceededError),
        (
            provider_error(litellm.PaymentRequiredError, "insufficient credits"),
            LLMQuotaExceededError,
        ),
        (
            provider_error(litellm.RateLimitError, "Your account has insufficient funds"),
            LLMQuotaExceededError,
        ),
        (
            provider_error(litellm.RateLimitError, "Rate limit reached for requests per min"),
            LLMRateLimitError,
        ),
        (provider_error(litellm.RateLimitError, "Too many requests, slow down"), LLMRateLimitError),
        (
            provider_error(litellm.BadRequestError, "The model `gpt-9` does not exist"),
            LLMModelNotFoundError,
        ),
        (provider_error(litellm.BadRequestError, "Invalid model: foo-bar"), LLMModelNotFoundError),
        (
            provider_error(litellm.BadRequestError, "max_tokens is too large"),
            LLMInvalidRequestError,
        ),
        (
            provider_error(litellm.BadRequestError, "The dataset does not exist"),
            LLMInvalidRequestError,
        ),
        (
            provider_error(litellm.AuthenticationError, "Incorrect API key provided"),
            LLMAuthenticationError,
        ),
        (
            provider_error(litellm.InternalServerError, "OpenAIException - Connection error."),
            LLMConnectionError,
        ),
        (
            provider_error(litellm.InternalServerError, "[Errno 111] Connection refused"),
            LLMConnectionError,
        ),
        (provider_error(litellm.InternalServerError, "getaddrinfo failed"), LLMConnectionError),
        (provider_error(litellm.InternalServerError, "upstream exploded"), LLMServiceError),
        (provider_error(litellm.APIConnectionError, "anything"), LLMConnectionError),
        (provider_error(litellm.Timeout, "Request timed out"), LLMTimeoutError),
    ],
)
async def test_provider_failures_are_classified_by_meaning(
    monkeypatch: pytest.MonkeyPatch, error: Exception, expected: type[LLMError]
) -> None:
    monkeypatch.setattr(litellm, "acompletion", raiser(error))

    with pytest.raises(LLMError) as caught:
        await LiteLLMClient().complete(request())

    assert type(caught.value) is expected


@pytest.mark.anyio
async def test_quota_detection_ignores_unrelated_authentication_failures(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    error = provider_error(
        litellm.AuthenticationError, "Invalid key. See billing docs: credit balance"
    )
    monkeypatch.setattr(litellm, "acompletion", raiser(error))

    with pytest.raises(LLMError) as caught:
        await LiteLLMClient().complete(request())

    assert type(caught.value) is LLMAuthenticationError


def test_quota_errors_are_not_rate_limit_errors_so_they_are_never_retried() -> None:
    assert not issubclass(LLMQuotaExceededError, LLMRateLimitError)
    assert issubclass(LLMQuotaExceededError, LLMError)


@pytest.mark.anyio
async def test_quota_error_keeps_status_and_scrubs_the_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    error = provider_error(litellm.RateLimitError, f"insufficient_quota for key {KEY}")
    monkeypatch.setattr(litellm, "acompletion", raiser(error))

    with pytest.raises(LLMQuotaExceededError) as caught:
        await LiteLLMClient().complete(request())

    assert caught.value.status_code == 429
    assert KEY not in (caught.value.detail or "")


@pytest.mark.anyio
async def test_stream_start_failures_are_classified_too(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        litellm, "acompletion", raiser(provider_error(litellm.RateLimitError, OPENAI_QUOTA))
    )

    with pytest.raises(LLMQuotaExceededError):
        async for _ in LiteLLMClient().stream(request()):
            pass


@pytest.mark.parametrize(
    "statement",
    ["import app.llm", "import app.llm.factory", "import app.main", "import app.api.v1.providers"],
)
def test_importing_the_app_does_not_load_litellm(statement: str) -> None:
    program = f"import sys; {statement}; assert 'litellm' not in sys.modules"

    result = subprocess.run(
        [sys.executable, "-c", program], check=False, capture_output=True, text=True
    )

    assert result.returncode == 0, result.stderr


def test_litellm_client_is_still_importable_from_the_package() -> None:
    from app.llm import LiteLLMClient as exported
    from app.llm.litellm_client import LiteLLMClient as direct

    assert exported is direct
