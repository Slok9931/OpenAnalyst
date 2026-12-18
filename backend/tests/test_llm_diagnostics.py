import pytest

from app.llm import (
    PROVIDERS,
    LLMAuthenticationError,
    LLMConfigurationError,
    LLMConnectionError,
    LLMError,
    LLMInvalidRequestError,
    LLMModelNotFoundError,
    LLMQuotaExceededError,
    LLMRateLimitError,
    LLMServiceError,
    LLMStructuredOutputError,
    LLMTimeoutError,
)
from app.llm.diagnostics import diagnose

HOSTED = ["openai", "anthropic", "gemini", "mistral", "groq", "openrouter"]
CUSTOM_BASE = ["ollama", "openai_compatible"]

EXPECTED_CODES = {
    LLMAuthenticationError: "invalid_api_key",
    LLMQuotaExceededError: "quota_exceeded",
    LLMRateLimitError: "rate_limited",
    LLMModelNotFoundError: "model_not_found",
    LLMTimeoutError: "timeout",
    LLMConnectionError: "network_error",
    LLMInvalidRequestError: "invalid_request",
    LLMServiceError: "provider_error",
    LLMError: "unknown_error",
    LLMConfigurationError: "unknown_error",
    LLMStructuredOutputError: "unknown_error",
}


def run(error: LLMError, provider: str, model: str = "some-model", timeout: float = 20.0):
    return diagnose(error, PROVIDERS[provider], model=model, timeout_seconds=timeout)


def build(cls: type[LLMError], **kwargs: object) -> LLMError:
    if cls is LLMStructuredOutputError:
        return LLMStructuredOutputError(raw_output="x")
    return cls(**kwargs)


@pytest.mark.parametrize("provider", list(PROVIDERS))
@pytest.mark.parametrize(("error_cls", "code"), list(EXPECTED_CODES.items()))
def test_every_error_type_maps_to_a_stable_code_for_every_provider(
    provider: str, error_cls: type[LLMError], code: str
) -> None:
    diagnosis = run(build(error_cls), provider)

    assert diagnosis.code == code
    assert diagnosis.message.strip()
    assert PROVIDERS[provider].display_name in diagnosis.message


def test_the_five_failures_named_in_the_plan_have_distinct_codes() -> None:
    codes = {
        run(LLMAuthenticationError(), "openai").code,
        run(LLMQuotaExceededError(), "openai").code,
        run(LLMModelNotFoundError(), "openai").code,
        run(LLMTimeoutError(), "openai").code,
        run(LLMConnectionError(), "openai").code,
    }

    assert codes == {
        "invalid_api_key",
        "quota_exceeded",
        "model_not_found",
        "timeout",
        "network_error",
    }


def test_rate_limit_and_quota_are_clearly_different_messages() -> None:
    quota = run(LLMQuotaExceededError(), "openai").message
    limit = run(LLMRateLimitError(), "openai").message

    assert "billing" in quota and "billing" not in limit
    assert "try again" in limit.lower()


@pytest.mark.parametrize("provider", HOSTED)
def test_hosted_model_not_found_names_the_model(provider: str) -> None:
    message = run(LLMModelNotFoundError(detail="NotFoundError: gone"), provider, "gpt-9").message

    assert "'gpt-9'" in message


def test_ollama_model_not_found_explains_how_to_pull_it() -> None:
    error = LLMModelNotFoundError(detail="NotFoundError: model 'llama9' not found, try pulling it")

    message = run(error, "ollama", "llama9").message

    assert "ollama pull llama9" in message


@pytest.mark.parametrize("provider", CUSTOM_BASE)
def test_not_found_without_a_model_mention_points_at_the_base_url(provider: str) -> None:
    error = LLMModelNotFoundError(detail="NotFoundError: 404 page not found")

    message = run(error, provider).message

    assert "base URL" in message
    assert "pull" not in message


def test_base_url_hint_matches_the_provider() -> None:
    error = LLMModelNotFoundError(detail="NotFoundError: 404 page not found")

    assert "/v1" in run(error, "openai_compatible").message
    assert "11434" in run(error, "ollama").message


@pytest.mark.parametrize("provider", CUSTOM_BASE)
def test_connection_errors_for_local_servers_mention_the_server_and_url(provider: str) -> None:
    message = run(LLMConnectionError(), provider).message

    assert "server is running" in message and "base URL" in message


@pytest.mark.parametrize("provider", HOSTED)
def test_connection_errors_for_hosted_providers_mention_the_internet(provider: str) -> None:
    message = run(LLMConnectionError(), provider).message

    assert "internet connection" in message


def test_authentication_hint_differs_for_keyless_providers() -> None:
    hosted = run(LLMAuthenticationError(), "openai").message
    local = run(LLMAuthenticationError(), "openai_compatible").message

    assert "API key is" not in local and "may require an API key" in local
    assert "Check that it is correct" in hosted


@pytest.mark.parametrize(
    ("seconds", "text"), [(20.0, "20 seconds"), (1.0, "1 second."), (2.5, "2.5 seconds")]
)
def test_timeout_message_states_the_limit(seconds: float, text: str) -> None:
    message = run(LLMTimeoutError(), "openai", timeout=seconds).message

    assert text in message


def test_messages_never_include_provider_detail_or_keys() -> None:
    error = LLMAuthenticationError(
        detail="AuthenticationError: Incorrect key sk-secret-should-never-appear-123456",
        status_code=401,
    )

    diagnosis = run(error, "openai")

    assert "sk-secret" not in diagnosis.message
    assert "Incorrect key" not in diagnosis.message
