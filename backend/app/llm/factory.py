from functools import lru_cache

from app.llm.client import LLMClient
from app.llm.litellm_client import LiteLLMClient


@lru_cache
def get_llm_client() -> LLMClient:
    return LiteLLMClient()
