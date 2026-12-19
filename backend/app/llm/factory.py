from functools import lru_cache

from app.llm.capabilities import ModelCatalog
from app.llm.client import LLMClient


@lru_cache
def get_llm_client() -> LLMClient:
    from app.llm.litellm_client import LiteLLMClient

    return LiteLLMClient()


@lru_cache
def get_model_catalog() -> ModelCatalog:
    from app.llm.litellm_catalog import LiteLLMCatalog

    return LiteLLMCatalog()
