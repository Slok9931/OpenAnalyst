from functools import lru_cache

from app.llm.client import LLMClient


@lru_cache
def get_llm_client() -> LLMClient:
    from app.llm.litellm_client import LiteLLMClient

    return LiteLLMClient()
