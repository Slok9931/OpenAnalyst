from typing import Any, cast

import litellm
import pytest
from pydantic import SecretStr

from app.llm import (
    PLACEHOLDER_API_KEY,
    PROVIDERS,
    CompletionRequest,
    LiteLLMClient,
    LLMConfigurationError,
    Message,
    build_llm_config,
    get_provider,
    list_providers,
)

KEY = "sk-test-1234567890abcdefghij"

EXPECTED_PROVIDERS = {
    "openai",
    "anthropic",
    "gemini",
    "mistral",
    "groq",
    "openrouter",
    "ollama",
    "openai_compatible",
}


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def test_registry_contains_every_planned_provider() -> None:
    assert set(PROVIDERS) == EXPECTED_PROVIDERS
    assert [spec.id for spec in list_providers()] == list(PROVIDERS)
    assert all(spec.display_name for spec in list_providers())


def test_registry_is_read_only() -> None:
    mutable = cast(Any, PROVIDERS)
    with pytest.raises(TypeError):
        mutable["evil"] = PROVIDERS["openai"]


def test_get_provider_is_case_and_whitespace_insensitive() -> None:
    assert get_provider("  OpenAI ").id == "openai"


def test_unknown_provider_lists_supported_ones() -> None:
    with pytest.raises(LLMConfigurationError) as caught:
        get_provider("skynet")

    assert "openai_compatible" in caught.value.message


@pytest.mark.parametrize(
    ("provider", "model", "expected_provider"),
    [
        ("openai", "gpt-4o-mini", "openai"),
        ("anthropic", "claude-sonnet-4-5", "anthropic"),
        ("gemini", "gemini-2.0-flash", "gemini"),
        ("mistral", "mistral-small-latest", "mistral"),
        ("groq", "llama-3.1-8b-instant", "groq"),
        ("openrouter", "openai/gpt-4o-mini", "openrouter"),
    ],
)
def test_hosted_providers_resolve_to_the_matching_litellm_provider(
    provider: str, model: str, expected_provider: str
) -> None:
    config = build_llm_config(provider, model, api_key=KEY)

    resolved = litellm.get_llm_provider(model=config.model)

    assert resolved[1] == expected_provider
    assert config.api_base is None
    assert config.api_key is not None
    assert config.api_key.get_secret_value() == KEY


def test_openrouter_keeps_the_upstream_vendor_in_the_model_name() -> None:
    config = build_llm_config("openrouter", "anthropic/claude-3.5-sonnet", api_key=KEY)

    assert config.model == "openrouter/anthropic/claude-3.5-sonnet"


def test_ollama_defaults_to_local_server_without_a_key() -> None:
    config = build_llm_config("ollama", "llama3.1")

    resolved = litellm.get_llm_provider(model=config.model, api_base=config.api_base)
    assert config.model == "ollama_chat/llama3.1"
    assert config.api_base == "http://localhost:11434"
    assert config.api_key is None
    assert resolved[1] == "ollama_chat"


def test_ollama_accepts_a_remote_base_url_and_trims_trailing_slash() -> None:
    config = build_llm_config("ollama", "llama3.1", api_base=" http://gpu-box:11434/ ")

    assert config.api_base == "http://gpu-box:11434"


def test_custom_endpoint_requires_a_base_url() -> None:
    with pytest.raises(LLMConfigurationError):
        build_llm_config("openai_compatible", "my-model")


def test_custom_endpoint_works_without_a_key() -> None:
    config = build_llm_config(
        "openai_compatible", "qwen2.5-7b", api_base="http://localhost:1234/v1"
    )

    resolved = litellm.get_llm_provider(model=config.model, api_base=config.api_base)
    assert config.model == "openai/qwen2.5-7b"
    assert config.api_base == "http://localhost:1234/v1"
    assert config.api_key is not None
    assert config.api_key.get_secret_value() == PLACEHOLDER_API_KEY
    assert resolved[1] == "openai"


def test_custom_endpoint_keeps_a_real_key_when_given() -> None:
    config = build_llm_config(
        "openai_compatible", "m", api_base="http://localhost:1234/v1", api_key=KEY
    )

    assert config.api_key is not None
    assert config.api_key.get_secret_value() == KEY


@pytest.mark.anyio
async def test_keyless_custom_endpoint_never_receives_an_environment_key(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "sk-operator-secret-do-not-leak-123456")
    calls: list[dict[str, Any]] = []
    real = litellm.acompletion

    async def fake(**call: Any) -> Any:
        calls.append(call)
        return await real(**call, mock_response="pong")

    monkeypatch.setattr(litellm, "acompletion", fake)
    config = build_llm_config("openai_compatible", "m", api_base="http://example.test/v1")

    await LiteLLMClient().complete(
        CompletionRequest(config=config, messages=[Message(role="user", content="hi")])
    )

    assert calls[0]["api_key"] == PLACEHOLDER_API_KEY


@pytest.mark.parametrize(
    "provider", ["openai", "anthropic", "gemini", "mistral", "groq", "openrouter"]
)
@pytest.mark.parametrize("key", [None, "", "   "])
def test_hosted_providers_require_an_api_key(provider: str, key: str | None) -> None:
    with pytest.raises(LLMConfigurationError) as caught:
        build_llm_config(provider, "some-model", api_key=key)

    assert "API key" in caught.value.message


@pytest.mark.parametrize(
    "provider", ["openai", "anthropic", "gemini", "mistral", "groq", "openrouter"]
)
def test_hosted_providers_reject_a_custom_base_url(provider: str) -> None:
    with pytest.raises(LLMConfigurationError):
        build_llm_config(provider, "some-model", api_key=KEY, api_base="https://example.test/v1")


@pytest.mark.parametrize(
    "base",
    [
        "localhost:1234",
        "ftp://example.test",
        "file:///etc/passwd",
        "http://",
        "https://user:pass@example.test/v1",
        "https://example.test/v1?api_key=abc",
        "https://example.test/v1#frag",
        "http://example.test:notaport/v1",
        "http://example.test:0/v1",
        "http://" + "a" * 3000,
    ],
)
def test_invalid_base_urls_are_rejected(base: str) -> None:
    with pytest.raises(LLMConfigurationError):
        build_llm_config("openai_compatible", "m", api_base=base)


@pytest.mark.parametrize(
    "base",
    ["https://user:hunter2@example.test/v1", "https://example.test/v1?api_key=hunter2"],
)
def test_rejected_base_urls_never_echo_embedded_secrets(base: str) -> None:
    with pytest.raises(LLMConfigurationError) as caught:
        build_llm_config("openai_compatible", "m", api_base=base)

    assert "hunter2" not in caught.value.message
    assert "hunter2" not in str(caught.value)


@pytest.mark.parametrize("model", ["", "   "])
def test_model_name_is_required(model: str) -> None:
    with pytest.raises(LLMConfigurationError):
        build_llm_config("ollama", model)


def test_key_and_model_are_trimmed_and_secret_input_is_accepted() -> None:
    config = build_llm_config("openai", "  gpt-4o-mini ", api_key=SecretStr(f"  {KEY}\n"))

    assert config.model == "openai/gpt-4o-mini"
    assert config.api_key is not None
    assert config.api_key.get_secret_value() == KEY


def test_timeout_is_passed_through_and_validated() -> None:
    assert build_llm_config("ollama", "m", timeout_seconds=5).timeout_seconds == 5
    with pytest.raises(ValueError):
        build_llm_config("ollama", "m", timeout_seconds=0)


def test_config_error_never_contains_the_api_key() -> None:
    with pytest.raises(LLMConfigurationError) as caught:
        build_llm_config("groq", "m", api_key=KEY, api_base="https://example.test")

    assert KEY not in caught.value.message
    assert KEY not in str(caught.value)


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("provider", "kwargs"),
    [
        ("openai", {"api_key": KEY}),
        ("ollama", {}),
        ("openai_compatible", {"api_base": "http://localhost:1234/v1"}),
    ],
)
async def test_built_config_drives_the_client_without_code_changes(
    monkeypatch: pytest.MonkeyPatch, provider: str, kwargs: dict[str, Any]
) -> None:
    calls: list[dict[str, Any]] = []
    real = litellm.acompletion

    async def fake(**call: Any) -> Any:
        calls.append(call)
        return await real(**call, mock_response="pong")

    monkeypatch.setattr(litellm, "acompletion", fake)
    config = build_llm_config(provider, "some-model", **kwargs)
    request = CompletionRequest(config=config, messages=[Message(role="user", content="ping")])

    response = await LiteLLMClient().complete(request)

    assert response.content == "pong"
    assert calls[0]["model"] == config.model
    assert calls[0].get("api_base") == config.api_base
    assert ("api_key" in calls[0]) == (config.api_key is not None)
