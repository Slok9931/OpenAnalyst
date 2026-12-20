import time
from collections.abc import AsyncIterator, Mapping
from types import SimpleNamespace
from typing import Any

import litellm
import pytest
from pydantic import SecretStr

from app.llm import (
    CatalogEntry,
    CompletionRequest,
    CostEstimate,
    LiteLLMClient,
    LLMConfig,
    Message,
    Usage,
    estimate_cost,
    get_model_catalog,
    get_provider,
    list_models,
)
from app.llm.litellm_catalog import LiteLLMCatalog
from app.llm.litellm_tokens import count_text_tokens, estimate_usage


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


class FakeCatalog:
    def __init__(self, entries: Mapping[tuple[str, str], CatalogEntry] | None = None) -> None:
        self.entries = dict(entries or {})

    def find(self, catalog_provider: str, model: str) -> CatalogEntry | None:
        return self.entries.get((catalog_provider, model))

    def chat_models(self, catalog_provider: str) -> Mapping[str, CatalogEntry]:
        return {}


PRICED = CatalogEntry(input_cost_per_token=1.5e-07, output_cost_per_token=6e-07)


def usage(prompt: int, completion: int) -> Usage:
    return Usage(
        prompt_tokens=prompt, completion_tokens=completion, total_tokens=prompt + completion
    )


def test_token_counts_grow_with_text_and_are_stable() -> None:
    short = count_text_tokens("hello")
    long = count_text_tokens("hello " * 200)

    assert short >= 1
    assert long > short * 50
    assert count_text_tokens("hello " * 200) == long
    assert count_text_tokens("") == 0


@pytest.mark.parametrize(
    "text", ["日本語のテキスト 🔑", "<|endoftext|> hi", "a" * 10000, "\x00\n\t"]
)
def test_token_counting_never_raises_on_unusual_text(text: str) -> None:
    assert count_text_tokens(text) > 0


def test_counting_falls_back_to_a_heuristic_when_the_tokenizer_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    class Broken:
        def encode(self, *args: Any, **kwargs: Any) -> list[int]:
            raise ValueError("tokenizer unavailable")

    monkeypatch.setattr(litellm, "encoding", Broken())

    assert count_text_tokens("x" * 40) == 10
    assert count_text_tokens("x") == 1


def test_counting_falls_back_when_the_tokenizer_is_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(litellm, "encoding", object())

    assert count_text_tokens("x" * 8) == 2


def test_estimate_usage_marks_itself_as_estimated_and_adds_message_overhead() -> None:
    messages = [Message(role="system", content="Be brief."), Message(role="user", content="Hi")]

    result = estimate_usage(messages, "Hello there")

    assert result.estimated is True
    assert result.total_tokens == result.prompt_tokens + result.completion_tokens
    content_only = count_text_tokens("Be brief.") + count_text_tokens("Hi")
    assert result.prompt_tokens > content_only
    assert result.completion_tokens == count_text_tokens("Hello there")


def test_estimating_is_fast_and_offline_even_for_llama_style_models(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def forbidden(*args: Any, **kwargs: Any) -> int:
        raise AssertionError("litellm.token_counter must not be used")

    monkeypatch.setattr(litellm, "token_counter", forbidden)
    started = time.perf_counter()

    estimate_usage([Message(role="user", content="How many rows?")], "There are 42 rows.")

    assert time.perf_counter() - started < 2


def request(model: str = "groq/llama-3.1-8b-instant") -> CompletionRequest:
    return CompletionRequest(
        config=LLMConfig(model=model, api_key=SecretStr("gsk_usageTestKey1234567890abcdef")),
        messages=[Message(role="user", content="How many rows?")],
    )


def choice_response(usage_value: Any) -> SimpleNamespace:
    return SimpleNamespace(
        choices=[
            SimpleNamespace(
                message=SimpleNamespace(content="There are 42 rows."), finish_reason="stop"
            )
        ],
        usage=usage_value,
        model="m",
    )


def install(monkeypatch: pytest.MonkeyPatch, result: Any) -> None:
    async def fake(**kwargs: Any) -> Any:
        return result

    monkeypatch.setattr(litellm, "acompletion", fake)


@pytest.mark.anyio
async def test_provider_reported_usage_is_kept_and_not_flagged(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reported = SimpleNamespace(prompt_tokens=7, completion_tokens=3, total_tokens=10)
    install(monkeypatch, choice_response(reported))

    response = await LiteLLMClient().complete(request())

    assert response.usage == Usage(
        prompt_tokens=7, completion_tokens=3, total_tokens=10, estimated=False
    )


@pytest.mark.anyio
@pytest.mark.parametrize(
    "missing",
    [
        None,
        SimpleNamespace(prompt_tokens=0, completion_tokens=0, total_tokens=0),
        SimpleNamespace(),
    ],
)
async def test_missing_usage_is_estimated_locally(
    monkeypatch: pytest.MonkeyPatch, missing: Any
) -> None:
    install(monkeypatch, choice_response(missing))

    response = await LiteLLMClient().complete(request())

    assert response.usage.estimated is True
    assert response.usage.prompt_tokens > 0
    assert response.usage.completion_tokens == count_text_tokens("There are 42 rows.")
    assert (
        response.usage.total_tokens
        == response.usage.prompt_tokens + response.usage.completion_tokens
    )


def stream_of(texts: list[str], usage_chunk: Any = None) -> Any:
    async def make(**kwargs: Any) -> AsyncIterator[Any]:
        async def generator() -> AsyncIterator[Any]:
            for text in texts:
                yield SimpleNamespace(
                    choices=[
                        SimpleNamespace(delta=SimpleNamespace(content=text), finish_reason=None)
                    ],
                    usage=None,
                )
            yield SimpleNamespace(
                choices=[
                    SimpleNamespace(delta=SimpleNamespace(content=None), finish_reason="stop")
                ],
                usage=None,
            )
            if usage_chunk is not None:
                yield SimpleNamespace(choices=[], usage=usage_chunk)

        return generator()

    return make


@pytest.mark.anyio
async def test_stream_without_usage_ends_with_an_estimated_usage_chunk(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(litellm, "acompletion", stream_of(["There ", "are 42 ", "rows."]))

    chunks = [chunk async for chunk in LiteLLMClient().stream(request())]

    usages = [chunk.usage for chunk in chunks if chunk.usage is not None]
    assert len(usages) == 1
    assert usages[0].estimated is True
    assert chunks[-1].usage is usages[0]
    assert usages[0].completion_tokens == count_text_tokens("There are 42 rows.")


@pytest.mark.anyio
async def test_stream_with_reported_usage_adds_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    reported = SimpleNamespace(prompt_tokens=9, completion_tokens=4, total_tokens=13)
    monkeypatch.setattr(litellm, "acompletion", stream_of(["a", "b"], reported))

    chunks = [chunk async for chunk in LiteLLMClient().stream(request())]

    usages = [chunk.usage for chunk in chunks if chunk.usage is not None]
    assert usages == [Usage(prompt_tokens=9, completion_tokens=4, total_tokens=13)]


@pytest.mark.anyio
async def test_stream_with_all_zero_usage_still_gets_an_estimate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    zeros = SimpleNamespace(prompt_tokens=0, completion_tokens=0, total_tokens=0)
    monkeypatch.setattr(litellm, "acompletion", stream_of(["hello"], zeros))

    chunks = [chunk async for chunk in LiteLLMClient().stream(request())]

    assert chunks[-1].usage is not None
    assert chunks[-1].usage.estimated is True
    assert chunks[-1].usage.total_tokens > 0


@pytest.mark.parametrize(
    ("provider", "model", "prompt", "completion", "expected"),
    [
        ("openai", "gpt-x", 1000, 500, 1000 * 1.5e-07 + 500 * 6e-07),
        ("openai", "gpt-x", 0, 0, 0.0),
        ("openai", "gpt-x", 3, 1, 3 * 1.5e-07 + 1 * 6e-07),
    ],
)
def test_cost_uses_catalog_prices_per_token(
    provider: str, model: str, prompt: int, completion: int, expected: float
) -> None:
    catalog = FakeCatalog({("openai", "gpt-x"): PRICED})

    result = estimate_cost(get_provider(provider), model, usage(prompt, completion), catalog)

    assert result.source == "catalog"
    assert result.amount_usd == pytest.approx(expected, abs=1e-9)


def test_cost_is_rounded_to_eight_decimals() -> None:
    catalog = FakeCatalog(
        {("openai", "m"): CatalogEntry(input_cost_per_token=1e-10, output_cost_per_token=1e-10)}
    )

    result = estimate_cost(get_provider("openai"), "m", usage(1, 1), catalog)

    assert result.amount_usd == 0.0


def test_unpriced_hosted_models_have_unknown_cost_not_zero() -> None:
    result = estimate_cost(get_provider("groq"), "new-model", usage(100, 100), FakeCatalog())

    assert result == CostEstimate(amount_usd=None, source="unknown")


def test_models_with_only_one_price_are_unknown() -> None:
    catalog = FakeCatalog({("openai", "m"): CatalogEntry(input_cost_per_token=1e-06)})

    assert estimate_cost(get_provider("openai"), "m", usage(10, 10), catalog).amount_usd is None


def test_local_ollama_models_are_free_even_when_unlisted() -> None:
    result = estimate_cost(get_provider("ollama"), "my-tune", usage(500, 500), FakeCatalog())

    assert result == CostEstimate(amount_usd=0.0, source="local")


def test_custom_endpoints_are_unknown_because_they_may_be_paid() -> None:
    result = estimate_cost(get_provider("openai_compatible"), "m", usage(500, 500), FakeCatalog())

    assert result == CostEstimate(amount_usd=None, source="unknown")


def test_blank_models_are_unknown() -> None:
    assert (
        estimate_cost(get_provider("openai"), "  ", usage(1, 1), FakeCatalog()).source == "unknown"
    )


def test_catalog_entries_reject_negative_prices() -> None:
    with pytest.raises(ValueError):
        CatalogEntry(input_cost_per_token=-1.0)


def test_adapter_maps_prices_and_ignores_malformed_ones(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        litellm,
        "model_cost",
        {
            "good": {
                "litellm_provider": "openai",
                "mode": "chat",
                "input_cost_per_token": 2e-06,
                "output_cost_per_token": 8,
            },
            "bad": {
                "litellm_provider": "openai",
                "mode": "chat",
                "input_cost_per_token": "free",
                "output_cost_per_token": -1,
            },
            "flag": {"litellm_provider": "openai", "mode": "chat", "input_cost_per_token": True},
        },
    )
    catalog = LiteLLMCatalog()

    good = catalog.find("openai", "good")
    bad = catalog.find("openai", "bad")
    flag = catalog.find("openai", "flag")

    assert good is not None and good.input_cost_per_token == 2e-06
    assert good.output_cost_per_token == 8.0
    assert bad == CatalogEntry()
    assert flag == CatalogEntry()


def test_real_litellm_prices_produce_a_positive_cost_for_a_priced_model() -> None:
    spec = get_provider("anthropic")
    catalog = get_model_catalog()
    priced = [
        item.id
        for item in list_models(spec, catalog)
        if (catalog.find("anthropic", item.id) or CatalogEntry()).input_cost_per_token
    ]

    result = estimate_cost(spec, priced[0], usage(1000, 1000), catalog)

    assert result.source == "catalog"
    assert result.amount_usd is not None and result.amount_usd > 0
