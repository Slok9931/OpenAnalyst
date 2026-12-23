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


def test_options_that_lowered_the_benchmark_score_stay_off() -> None:
    chosen = choose("ollama", "qwen2.5-coder:3b", supports_json_schema=True)

    assert (chosen.mode, chosen.output) == ("sql", "text")
    assert not chosen.plan and not chosen.list_columns
    assert chosen.examples == 3 and chosen.temperature == 0


def test_thinking_is_turned_off_only_for_ollama() -> None:
    assert choose("ollama", "qwen3:4b").apply_to(build_llm_config("ollama", "m")).disable_thinking
    assert not choose("groq", "qwen3-4b").disable_thinking


def test_local_models_get_time_to_load() -> None:
    assert build_llm_config("ollama", "m").timeout_seconds == LOCAL_TIMEOUT_SECONDS
    assert build_llm_config("groq", "m", api_key="k").timeout_seconds == 60
