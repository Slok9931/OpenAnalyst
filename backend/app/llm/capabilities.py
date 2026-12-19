from collections.abc import Mapping
from typing import Literal, Protocol

from pydantic import BaseModel, ConfigDict, Field

from app.llm.providers import ProviderSpec

CapabilitySource = Literal["catalog", "provider_default", "unknown"]


class CatalogEntry(BaseModel):
    model_config = ConfigDict(frozen=True)

    context_window: int | None = Field(default=None, gt=0)
    max_output_tokens: int | None = Field(default=None, gt=0)
    supports_json_schema: bool | None = None
    supports_tool_calling: bool | None = None
    supports_streaming: bool | None = None
    input_cost_per_token: float | None = Field(default=None, ge=0)
    output_cost_per_token: float | None = Field(default=None, ge=0)


class ModelCatalog(Protocol):
    def find(self, catalog_provider: str, model: str) -> CatalogEntry | None: ...

    def chat_models(self, catalog_provider: str) -> Mapping[str, CatalogEntry]: ...


class ModelCapabilities(BaseModel):
    supports_json_schema: bool | None = None
    supports_tool_calling: bool | None = None
    supports_streaming: bool = True
    context_window: int | None = None
    context_window_is_upper_bound: bool = False
    max_output_tokens: int | None = None
    source: CapabilitySource = "unknown"


class ModelEntry(BaseModel):
    id: str
    capabilities: ModelCapabilities


class _ProviderDefaults(BaseModel):
    model_config = ConfigDict(frozen=True)

    supports_json_schema: bool | None = None
    supports_tool_calling: bool | None = None


_PROVIDER_DEFAULTS: Mapping[str, _ProviderDefaults] = {
    "ollama": _ProviderDefaults(supports_json_schema=True),
}


def _merge(spec: ProviderSpec, entry: CatalogEntry | None) -> ModelCapabilities:
    defaults = _PROVIDER_DEFAULTS.get(spec.id)
    if entry is None and defaults is None:
        return ModelCapabilities()
    known = entry or CatalogEntry()
    fallback = defaults or _ProviderDefaults()
    json_schema = known.supports_json_schema
    tool_calling = known.supports_tool_calling
    return ModelCapabilities(
        supports_json_schema=(
            json_schema if json_schema is not None else fallback.supports_json_schema
        ),
        supports_tool_calling=(
            tool_calling if tool_calling is not None else fallback.supports_tool_calling
        ),
        supports_streaming=known.supports_streaming is not False,
        context_window=known.context_window,
        context_window_is_upper_bound=spec.supports_api_base and known.context_window is not None,
        max_output_tokens=known.max_output_tokens,
        source="catalog" if entry is not None else "provider_default",
    )


def get_model_capabilities(
    spec: ProviderSpec, model: str, catalog: ModelCatalog
) -> ModelCapabilities:
    name = model.strip()
    entry = (
        catalog.find(spec.catalog_provider, name)
        if spec.catalog_provider is not None and name
        else None
    )
    return _merge(spec, entry)


def list_models(spec: ProviderSpec, catalog: ModelCatalog) -> list[ModelEntry]:
    if spec.catalog_provider is None:
        return []
    return [
        ModelEntry(id=model_id, capabilities=_merge(spec, entry))
        for model_id, entry in sorted(catalog.chat_models(spec.catalog_provider).items())
    ]
