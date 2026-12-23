import pytest

from app.llm.capabilities import ModelCapabilities
from app.llm.providers import LOCAL_TIMEOUT_SECONDS, build_llm_config, get_provider
from app.llm.strategy import Strategy, choose_strategy, model_size


@pytest.mark.parametrize(
    ("model", "size"),
    [
        ("llama3.1:8b", 8),
        ("llama-3.1-8b-instant", 8),
        ("qwen2.5-coder:1.5b-instruct-q4", 1.5),
        ("llama-3.3-70b-versatile", 70),
        ("gpt-4o-mini", None),
        ("mixtral-8x7b", None),
    ],
)
def test_reads_the_size_from_the_name(model: str, size: float | None) -> None:
    assert model_size(model) == size


def choose(provider: str, model: str, **flags: bool) -> Strategy:
    return choose_strategy(get_provider(provider), model, ModelCapabilities(**flags))


def test_output_is_constrained_by_what_the_model_supports() -> None:
    both = {"supports_json_schema": True, "supports_tool_calling": True}

    assert choose("openai", "large", **both).output == "json_schema"
    assert choose("openai", "large", supports_tool_calling=True).output == "tool"
    assert choose("openai", "large").output == "text"


def test_thinking_is_turned_off_only_for_ollama() -> None:
    assert choose("ollama", "qwen3:4b").apply_to(build_llm_config("ollama", "m")).disable_thinking
    assert not choose("groq", "qwen3-4b").disable_thinking


def test_local_models_get_time_to_load() -> None:
    assert build_llm_config("ollama", "m").timeout_seconds == LOCAL_TIMEOUT_SECONDS
    assert build_llm_config("groq", "m", api_key="k").timeout_seconds == 60
