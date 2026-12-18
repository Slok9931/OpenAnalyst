from typing import TYPE_CHECKING, Any

from app.llm.client import LLMClient
from app.llm.errors import (
    LLMAuthenticationError,
    LLMConfigurationError,
    LLMConfigurationNotFoundError,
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
from app.llm.factory import get_llm_client
from app.llm.providers import (
    PLACEHOLDER_API_KEY,
    PROVIDERS,
    ProviderId,
    ProviderSpec,
    build_llm_config,
    get_provider,
    list_providers,
)
from app.llm.types import (
    CompletionRequest,
    CompletionResponse,
    LLMConfig,
    Message,
    StreamChunk,
    StructuredResponse,
    Usage,
)

if TYPE_CHECKING:
    from app.llm.litellm_client import LiteLLMClient


def __getattr__(name: str) -> Any:
    if name == "LiteLLMClient":
        from app.llm.litellm_client import LiteLLMClient

        return LiteLLMClient
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = [
    "PLACEHOLDER_API_KEY",
    "PROVIDERS",
    "CompletionRequest",
    "CompletionResponse",
    "LLMAuthenticationError",
    "LLMClient",
    "LLMConfig",
    "LLMConfigurationError",
    "LLMConfigurationNotFoundError",
    "LLMConnectionError",
    "LLMError",
    "LLMInvalidRequestError",
    "LLMModelNotFoundError",
    "LLMQuotaExceededError",
    "LLMRateLimitError",
    "LLMServiceError",
    "LLMStructuredOutputError",
    "LLMTimeoutError",
    "LiteLLMClient",
    "Message",
    "ProviderId",
    "ProviderSpec",
    "StreamChunk",
    "StructuredResponse",
    "Usage",
    "build_llm_config",
    "get_llm_client",
    "get_provider",
    "list_providers",
]
