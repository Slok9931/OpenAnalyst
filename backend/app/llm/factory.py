from functools import lru_cache

from app.core.config import get_settings
from app.llm.capabilities import ModelCatalog
from app.llm.client import LLMClient
from app.llm.retry import RetryingLLMClient, RetryPolicy


@lru_cache
def get_llm_client() -> LLMClient:
    from app.llm.litellm_client import LiteLLMClient

    settings = get_settings()
    policy = RetryPolicy(
        max_retries=settings.llm_max_retries,
        base_delay_seconds=settings.llm_retry_base_delay_seconds,
    )
    client: LLMClient = RetryingLLMClient(LiteLLMClient(), policy)
    if settings.demo_mode:
        from app.llm.demo_client import DemoLLMClient

        client = DemoLLMClient(client)
    return client


@lru_cache
def get_model_catalog() -> ModelCatalog:
    from app.llm.litellm_catalog import LiteLLMCatalog

    return LiteLLMCatalog()
