from collections.abc import Mapping
from typing import Any

import litellm

from app.llm.capabilities import CatalogEntry

SAMPLE_ENTRY = "sample_spec"


def _flag(value: Any) -> bool | None:
    return value if isinstance(value, bool) else None


def _positive_int(value: Any) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
        return value
    return None


def _price(value: Any) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool) and value >= 0:
        return float(value)
    return None


def _owned_info(info: Any, catalog_provider: str) -> Mapping[str, Any] | None:
    if isinstance(info, dict) and info.get("litellm_provider") == catalog_provider:
        return info
    return None


def _to_entry(info: Mapping[str, Any]) -> CatalogEntry:
    return CatalogEntry(
        context_window=_positive_int(info.get("max_input_tokens")),
        max_output_tokens=_positive_int(info.get("max_output_tokens")),
        supports_json_schema=_flag(info.get("supports_response_schema")),
        supports_tool_calling=_flag(info.get("supports_function_calling")),
        supports_streaming=_flag(info.get("supports_native_streaming")),
        input_cost_per_token=_price(info.get("input_cost_per_token")),
        output_cost_per_token=_price(info.get("output_cost_per_token")),
    )


class LiteLLMCatalog:
    def find(self, catalog_provider: str, model: str) -> CatalogEntry | None:
        costs: Mapping[str, Any] = litellm.model_cost
        for key in (f"{catalog_provider}/{model}", model):
            info = _owned_info(costs.get(key), catalog_provider)
            if info is not None:
                return _to_entry(info)
        return None

    def chat_models(self, catalog_provider: str) -> Mapping[str, CatalogEntry]:
        prefix = f"{catalog_provider}/"
        models: dict[str, CatalogEntry] = {}
        for key, raw in litellm.model_cost.items():
            info = _owned_info(raw, catalog_provider)
            if key == SAMPLE_ENTRY or info is None or info.get("mode") != "chat":
                continue
            model_id = key.removeprefix(prefix)
            models[model_id] = _to_entry(info)
        return models
