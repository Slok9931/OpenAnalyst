from collections.abc import Mapping
from types import MappingProxyType
from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, SecretStr

from app.core.config import get_settings
from app.llm.errors import LLMConfigurationError
from app.llm.types import LLMConfig

ProviderId = Literal[
    "openai",
    "anthropic",
    "gemini",
    "mistral",
    "groq",
    "openrouter",
    "ollama",
    "openai_compatible",
    "demo",
]

DEFAULT_TIMEOUT_SECONDS = 60.0
# A local model may first have to load, and Ollama stops loading if the caller hangs up.
LOCAL_TIMEOUT_SECONDS = 300.0
PLACEHOLDER_API_KEY = "not-needed"
MAX_API_BASE_CHARS = 2048


class ProviderSpec(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: ProviderId
    display_name: str
    litellm_prefix: str
    requires_api_key: bool = True
    supports_api_base: bool = False
    requires_api_base: bool = False
    default_api_base: str | None = None
    placeholder_api_key: str | None = None
    catalog_provider: str | None = None
    runs_locally: bool = False
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS


_SPECS: tuple[ProviderSpec, ...] = (
    ProviderSpec(
        id="openai", display_name="OpenAI", litellm_prefix="openai", catalog_provider="openai"
    ),
    ProviderSpec(
        id="anthropic",
        display_name="Anthropic",
        litellm_prefix="anthropic",
        catalog_provider="anthropic",
    ),
    ProviderSpec(
        id="gemini",
        display_name="Google Gemini",
        litellm_prefix="gemini",
        catalog_provider="gemini",
    ),
    ProviderSpec(
        id="mistral", display_name="Mistral", litellm_prefix="mistral", catalog_provider="mistral"
    ),
    ProviderSpec(id="groq", display_name="Groq", litellm_prefix="groq", catalog_provider="groq"),
    ProviderSpec(
        id="openrouter",
        display_name="OpenRouter",
        litellm_prefix="openrouter",
        catalog_provider="openrouter",
    ),
    ProviderSpec(
        id="ollama",
        display_name="Ollama",
        litellm_prefix="ollama_chat",
        requires_api_key=False,
        supports_api_base=True,
        default_api_base="http://localhost:11434",
        catalog_provider="ollama",
        runs_locally=True,
        timeout_seconds=LOCAL_TIMEOUT_SECONDS,
    ),
    ProviderSpec(
        id="openai_compatible",
        display_name="OpenAI-compatible endpoint",
        litellm_prefix="openai",
        requires_api_key=False,
        supports_api_base=True,
        requires_api_base=True,
        placeholder_api_key=PLACEHOLDER_API_KEY,
        timeout_seconds=LOCAL_TIMEOUT_SECONDS,
    ),
)

PROVIDERS: Mapping[str, ProviderSpec] = MappingProxyType({spec.id: spec for spec in _SPECS})

# Only on a server in demo mode. Its answers come from app/llm/demo_client.py.
DEMO = ProviderSpec(
    id="demo",
    display_name="Demo (no key needed)",
    litellm_prefix="demo",
    requires_api_key=False,
    runs_locally=True,
)


def list_providers() -> list[ProviderSpec]:
    """The providers this server allows."""
    own_address = get_settings().custom_model_addresses_enabled
    specs = [spec for spec in _SPECS if own_address or not spec.supports_api_base]
    return [*specs, DEMO] if get_settings().demo_mode else specs


def get_provider(provider_id: str) -> ProviderSpec:
    name = provider_id.strip().lower()
    if name == DEMO.id and get_settings().demo_mode:
        return DEMO
    spec = PROVIDERS.get(name)
    if spec is None:
        supported = ", ".join(PROVIDERS)
        raise LLMConfigurationError(f"Unknown provider. Supported providers: {supported}")
    return spec


def _normalize_api_base(value: str) -> str:
    candidate = value.strip()
    if not candidate or len(candidate) > MAX_API_BASE_CHARS:
        raise LLMConfigurationError("The base URL is empty or too long")
    try:
        parts = urlsplit(candidate)
        hostname = parts.hostname
        port = parts.port
    except ValueError:
        raise LLMConfigurationError("The base URL is not valid") from None
    if port == 0 or parts.scheme not in ("http", "https") or not hostname:
        raise LLMConfigurationError("The base URL must start with http:// or https:// and a host")
    if parts.username is not None or parts.password is not None:
        raise LLMConfigurationError("The base URL must not contain credentials")
    if parts.query or parts.fragment:
        raise LLMConfigurationError("The base URL must not contain a query string or fragment")
    return candidate.rstrip("/")


def build_llm_config(
    provider_id: str,
    model: str,
    *,
    api_key: str | SecretStr | None = None,
    api_base: str | None = None,
    timeout_seconds: float | None = None,
) -> LLMConfig:
    spec = get_provider(provider_id)
    if spec.supports_api_base and not get_settings().custom_model_addresses_enabled:
        raise LLMConfigurationError(f"{spec.display_name} is turned off on this server")

    model_name = model.strip()
    if not model_name:
        raise LLMConfigurationError("A model name is required")

    raw_key = api_key.get_secret_value() if isinstance(api_key, SecretStr) else api_key
    key = raw_key.strip() if raw_key else ""
    if spec.requires_api_key and not key:
        raise LLMConfigurationError(f"{spec.display_name} requires an API key")
    key = key or spec.placeholder_api_key or ""

    base = api_base.strip() if api_base else ""
    if base and not spec.supports_api_base:
        raise LLMConfigurationError(f"{spec.display_name} does not accept a custom base URL")
    if not base:
        base = spec.default_api_base or ""
    if spec.requires_api_base and not base:
        raise LLMConfigurationError(f"{spec.display_name} requires a base URL")

    return LLMConfig(
        model=f"{spec.litellm_prefix}/{model_name}",
        api_key=SecretStr(key) if key else None,
        api_base=_normalize_api_base(base) if base else None,
        timeout_seconds=spec.timeout_seconds if timeout_seconds is None else timeout_seconds,
    )
