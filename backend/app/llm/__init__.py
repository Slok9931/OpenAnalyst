from typing import TYPE_CHECKING, Any

from app.llm.cancellation import run_cancellable
from app.llm.capabilities import (
    CapabilitySource,
    CatalogEntry,
    ModelCapabilities,
    ModelCatalog,
    ModelEntry,
    get_model_capabilities,
    list_models,
)
from app.llm.client import LLMClient
from app.llm.errors import (
    LLMAuthenticationError,
    LLMCancelledError,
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
from app.llm.factory import get_llm_client, get_model_catalog
from app.llm.providers import (
    PLACEHOLDER_API_KEY,
    PROVIDERS,
    ProviderId,
    ProviderSpec,
    build_llm_config,
    get_provider,
    list_providers,
)
from app.llm.retry import RetryingLLMClient, RetryPolicy
from app.llm.types import (
    CompletionRequest,
    CompletionResponse,
    LLMConfig,
    Message,
    StreamChunk,
    StructuredResponse,
    Usage,
)
from app.llm.usage import CostEstimate, CostSource, estimate_cost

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
    "CapabilitySource",
    "CatalogEntry",
    "CompletionRequest",
    "CompletionResponse",
    "CostEstimate",
    "CostSource",
    "LLMAuthenticationError",
    "LLMCancelledError",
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
    "ModelCapabilities",
    "ModelCatalog",
    "ModelEntry",
    "ProviderId",
    "ProviderSpec",
    "RetryPolicy",
    "RetryingLLMClient",
    "StreamChunk",
    "StructuredResponse",
    "Usage",
    "build_llm_config",
    "estimate_cost",
    "get_llm_client",
    "get_model_capabilities",
    "get_model_catalog",
    "get_provider",
    "list_models",
    "list_providers",
    "run_cancellable",
]
