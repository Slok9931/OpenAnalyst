from collections.abc import Mapping
from typing import Any

import litellm
import pytest

from app.llm import (
    CatalogEntry,
    ModelCapabilities,
    get_model_capabilities,
    get_model_catalog,
    get_provider,
    list_models,
)
from app.llm.litellm_catalog import LiteLLMCatalog

PROVIDER_IDS = [
    "openai",
    "anthropic",
    "gemini",
    "mistral",
    "groq",
    "openrouter",
    "ollama",
    "openai_compatible",
]


class FakeCatalog:
    def __init__(self, entries: Mapping[tuple[str, str], CatalogEntry] | None = None) -> None:
        self.entries = dict(entries or {})
        self.lookups: list[tuple[str, str]] = []

    def find(self, catalog_provider: str, model: str) -> CatalogEntry | None:
        self.lookups.append((catalog_provider, model))
        return self.entries.get((catalog_provider, model))

    def chat_models(self, catalog_provider: str) -> Mapping[str, CatalogEntry]:
        return {
            model: entry
            for (provider, model), entry in self.entries.items()
            if provider == catalog_provider
        }


FULL = CatalogEntry(
    context_window=128000,
    max_output_tokens=16384,
    supports_json_schema=True,
    supports_tool_calling=True,
    supports_streaming=True,
)


def test_known_model_reports_catalog_values() -> None:
    catalog = FakeCatalog({("openai", "gpt-x"): FULL})

    result = get_model_capabilities(get_provider("openai"), "gpt-x", catalog)

    assert result == ModelCapabilities(
        supports_json_schema=True,
        supports_tool_calling=True,
        supports_streaming=True,
        context_window=128000,
        max_output_tokens=16384,
        source="catalog",
    )


def test_explicit_false_is_preserved_and_distinct_from_unknown() -> None:
    entry = CatalogEntry(supports_json_schema=False, supports_tool_calling=None)
    catalog = FakeCatalog({("groq", "m"): entry})

    result = get_model_capabilities(get_provider("groq"), "m", catalog)

    assert result.supports_json_schema is False
    assert result.supports_tool_calling is None
    assert result.source == "catalog"


@pytest.mark.parametrize(
    "provider", ["openai", "anthropic", "gemini", "mistral", "groq", "openrouter"]
)
def test_unknown_hosted_models_are_unknown_not_unsupported(provider: str) -> None:
    result = get_model_capabilities(get_provider(provider), "brand-new-model", FakeCatalog())

    assert result.supports_json_schema is None
    assert result.supports_tool_calling is None
    assert result.context_window is None
    assert result.source == "unknown"


def test_streaming_defaults_to_supported_unless_the_catalog_says_otherwise() -> None:
    catalog = FakeCatalog(
        {
            ("openai", "a"): CatalogEntry(supports_streaming=None),
            ("openai", "b"): CatalogEntry(supports_streaming=False),
        }
    )
    spec = get_provider("openai")

    assert get_model_capabilities(spec, "zzz", catalog).supports_streaming is True
    assert get_model_capabilities(spec, "a", catalog).supports_streaming is True
    assert get_model_capabilities(spec, "b", catalog).supports_streaming is False


def test_ollama_assumes_json_schema_support_but_not_tool_calling() -> None:
    result = get_model_capabilities(get_provider("ollama"), "my-finetune", FakeCatalog())

    assert result.supports_json_schema is True
    assert result.supports_tool_calling is None
    assert result.source == "provider_default"


def test_catalog_values_win_over_provider_defaults() -> None:
    catalog = FakeCatalog(
        {("ollama", "tiny"): CatalogEntry(supports_json_schema=False, supports_tool_calling=True)}
    )

    result = get_model_capabilities(get_provider("ollama"), "tiny", catalog)

    assert result.supports_json_schema is False
    assert result.supports_tool_calling is True
    assert result.source == "catalog"


def test_custom_openai_compatible_endpoints_are_fully_unknown_and_skip_the_catalog() -> None:
    catalog = FakeCatalog()

    result = get_model_capabilities(get_provider("openai_compatible"), "anything", catalog)

    assert result.source == "unknown"
    assert result.supports_json_schema is None
    assert result.supports_streaming is True
    assert catalog.lookups == []


def test_self_hosted_context_windows_are_marked_as_upper_bounds() -> None:
    catalog = FakeCatalog({("ollama", "llama"): CatalogEntry(context_window=131072)})

    local = get_model_capabilities(get_provider("ollama"), "llama", catalog)
    hosted = get_model_capabilities(
        get_provider("openai"), "gpt", FakeCatalog({("openai", "gpt"): FULL})
    )

    assert local.context_window == 131072 and local.context_window_is_upper_bound is True
    assert hosted.context_window_is_upper_bound is False
    assert get_model_capabilities(get_provider("ollama"), "none", catalog).context_window is None
    assert (
        get_model_capabilities(
            get_provider("ollama"), "none", catalog
        ).context_window_is_upper_bound
        is False
    )


def test_model_names_are_trimmed_and_blank_names_skip_the_catalog() -> None:
    catalog = FakeCatalog({("openai", "gpt-x"): FULL})
    spec = get_provider("openai")

    assert get_model_capabilities(spec, "  gpt-x ", catalog).source == "catalog"
    assert get_model_capabilities(spec, "   ", catalog).source == "unknown"
    assert catalog.lookups == [("openai", "gpt-x")]


def test_list_models_is_sorted_and_scoped_to_the_provider() -> None:
    catalog = FakeCatalog(
        {
            ("openai", "gpt-b"): FULL,
            ("openai", "gpt-a"): CatalogEntry(),
            ("anthropic", "claude"): FULL,
        }
    )

    models = list_models(get_provider("openai"), catalog)

    assert [item.id for item in models] == ["gpt-a", "gpt-b"]
    assert models[1].capabilities.source == "catalog"


def test_list_models_is_empty_for_providers_without_a_catalog() -> None:
    assert list_models(get_provider("openai_compatible"), FakeCatalog()) == []


def test_every_provider_declares_a_catalog_namespace_or_none() -> None:
    namespaces = {pid: get_provider(pid).catalog_provider for pid in PROVIDER_IDS}

    assert namespaces["openai_compatible"] is None
    assert namespaces["ollama"] == "ollama"
    assert all(value for pid, value in namespaces.items() if pid != "openai_compatible")


@pytest.mark.parametrize(
    "kwargs", [{"context_window": 0}, {"context_window": -5}, {"max_output_tokens": 0}]
)
def test_catalog_entries_reject_nonsensical_sizes(kwargs: dict[str, int]) -> None:
    with pytest.raises(ValueError):
        CatalogEntry(**kwargs)


@pytest.fixture
def fake_model_cost(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    costs: dict[str, Any] = {
        "sample_spec": {"litellm_provider": "openai", "mode": "chat", "max_input_tokens": 1},
        "gpt-4o-mini": {
            "litellm_provider": "openai",
            "mode": "chat",
            "max_input_tokens": 128000,
            "max_output_tokens": 16384,
            "supports_response_schema": True,
            "supports_function_calling": True,
        },
        "text-embedding-3-small": {"litellm_provider": "openai", "mode": "embedding"},
        "gemini/gemini-2.0-flash": {
            "litellm_provider": "gemini",
            "mode": "chat",
            "max_input_tokens": 1048576,
            "supports_response_schema": False,
            "supports_native_streaming": False,
        },
        "openrouter/openai/gpt-4o": {
            "litellm_provider": "openrouter",
            "mode": "chat",
            "max_input_tokens": "not-a-number",
            "supports_function_calling": "yes",
        },
        "ollama/llama3.1": {"litellm_provider": "ollama", "mode": "chat", "max_input_tokens": 8192},
        "ollama/codellama": {"litellm_provider": "ollama", "mode": "completion"},
        "llama3.1": {"litellm_provider": "bedrock", "mode": "chat", "max_input_tokens": 999},
        "broken-entry": "not a dict",
    }
    monkeypatch.setattr(litellm, "model_cost", costs)
    return costs


def test_adapter_finds_bare_and_prefixed_catalog_keys(fake_model_cost: dict[str, Any]) -> None:
    catalog = LiteLLMCatalog()

    bare = catalog.find("openai", "gpt-4o-mini")
    prefixed = catalog.find("gemini", "gemini-2.0-flash")

    assert bare == CatalogEntry(
        context_window=128000,
        max_output_tokens=16384,
        supports_json_schema=True,
        supports_tool_calling=True,
    )
    assert prefixed is not None
    assert prefixed.supports_json_schema is False
    assert prefixed.supports_streaming is False


def test_adapter_never_matches_another_providers_entry(fake_model_cost: dict[str, Any]) -> None:
    catalog = LiteLLMCatalog()

    assert catalog.find("ollama", "llama3.1") == CatalogEntry(context_window=8192)
    assert catalog.find("groq", "llama3.1") is None
    assert catalog.find("openai", "gemini-2.0-flash") is None
    assert catalog.find("openai", "broken-entry") is None


def test_adapter_ignores_malformed_values(fake_model_cost: dict[str, Any]) -> None:
    entry = LiteLLMCatalog().find("openrouter", "openai/gpt-4o")

    assert entry == CatalogEntry()


def test_adapter_lists_only_chat_models_and_strips_the_provider_prefix(
    fake_model_cost: dict[str, Any],
) -> None:
    catalog = LiteLLMCatalog()

    assert sorted(catalog.chat_models("openai")) == ["gpt-4o-mini"]
    assert sorted(catalog.chat_models("gemini")) == ["gemini-2.0-flash"]
    assert sorted(catalog.chat_models("openrouter")) == ["openai/gpt-4o"]
    assert sorted(catalog.chat_models("ollama")) == ["llama3.1"]
    assert catalog.chat_models("groq") == {}


def test_adapter_end_to_end_through_the_capability_layer(
    fake_model_cost: dict[str, Any],
) -> None:
    result = get_model_capabilities(get_provider("openai"), "gpt-4o-mini", LiteLLMCatalog())

    assert result.supports_json_schema is True
    assert result.context_window == 128000
    assert result.source == "catalog"


@pytest.mark.parametrize("provider", [pid for pid in PROVIDER_IDS if pid != "openai_compatible"])
def test_real_litellm_data_lists_well_formed_models_for_every_catalog_provider(
    provider: str,
) -> None:
    models = list_models(get_provider(provider), get_model_catalog())

    assert models
    assert [item.id for item in models] == sorted(item.id for item in models)
    for item in models:
        caps = item.capabilities
        assert caps.source == "catalog"
        assert caps.context_window is None or caps.context_window > 0
        assert isinstance(caps.supports_streaming, bool)
        assert not item.id.startswith(f"{provider}/")


def test_real_litellm_data_round_trips_a_listed_model_through_lookup() -> None:
    spec = get_provider("anthropic")
    catalog = get_model_catalog()
    listed = list_models(spec, catalog)[0]

    looked_up = get_model_capabilities(spec, listed.id, catalog)

    assert looked_up == listed.capabilities
