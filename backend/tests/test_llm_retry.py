import logging
import random
from collections.abc import AsyncIterator
from typing import TypeVar

import pytest
from pydantic import BaseModel, SecretStr

from app.llm import (
    CompletionRequest,
    CompletionResponse,
    LLMAuthenticationError,
    LLMConfig,
    LLMConnectionError,
    LLMError,
    LLMInvalidRequestError,
    LLMModelNotFoundError,
    LLMQuotaExceededError,
    LLMRateLimitError,
    LLMServiceError,
    LLMStructuredOutputError,
    LLMTimeoutError,
    Message,
    RetryingLLMClient,
    RetryPolicy,
    StreamChunk,
    StructuredResponse,
)

T = TypeVar("T", bound=BaseModel)

KEY = "gsk_retryTestKey1234567890abcdefXYZ"


class Answer(BaseModel):
    value: int


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def make_request(**overrides: object) -> CompletionRequest:
    return CompletionRequest(
        config=LLMConfig(model="openai/gpt-4o-mini", api_key=SecretStr(KEY)),
        messages=[Message(role="user", content="hi")],
        **overrides,
    )


OK = CompletionResponse(content="ok", model="m")


class Script:
    def __init__(self, *outcomes: object) -> None:
        self.outcomes = list(outcomes)
        self.calls = 0

    def next(self) -> object:
        self.calls += 1
        outcome = self.outcomes.pop(0) if len(self.outcomes) > 1 else self.outcomes[0]
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome


class ScriptedClient:
    def __init__(self, *outcomes: object) -> None:
        self.script = Script(*outcomes)

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        result = self.script.next()
        assert isinstance(result, CompletionResponse)
        return result

    async def complete_structured(
        self, request: CompletionRequest, schema: type[T]
    ) -> StructuredResponse[T]:
        result = self.script.next()
        assert isinstance(result, StructuredResponse)
        return result

    def stream(self, request: CompletionRequest) -> AsyncIterator[StreamChunk]:
        return self._stream()

    async def _stream(self) -> AsyncIterator[StreamChunk]:
        items = self.script.next()
        assert isinstance(items, list)
        for item in items:
            if isinstance(item, BaseException):
                raise item
            yield item


class Clock:
    def __init__(self) -> None:
        self.now = 0.0
        self.sleeps: list[float] = []

    def time(self) -> float:
        return self.now

    async def sleep(self, seconds: float) -> None:
        self.sleeps.append(seconds)
        self.now += seconds


def build(
    inner: ScriptedClient, clock: Clock | None = None, **policy: object
) -> tuple[RetryingLLMClient, Clock]:
    ticker = clock or Clock()
    client = RetryingLLMClient(
        inner,
        RetryPolicy(**policy),
        sleep=ticker.sleep,
        clock=ticker.time,
        rng=random.Random(7),
    )
    return client, ticker


@pytest.mark.anyio
async def test_a_first_try_success_never_sleeps() -> None:
    client, clock = build(ScriptedClient(OK))

    assert (await client.complete(make_request())).content == "ok"
    assert clock.sleeps == []


@pytest.mark.anyio
@pytest.mark.parametrize(
    "error",
    [LLMRateLimitError(status_code=429), LLMServiceError(status_code=503), LLMConnectionError()],
)
async def test_transient_errors_are_retried_until_success(error: LLMError) -> None:
    inner = ScriptedClient(error, error, OK)
    client, clock = build(inner, max_retries=2)

    response = await client.complete(make_request())

    assert response.content == "ok"
    assert inner.script.calls == 3
    assert len(clock.sleeps) == 2


@pytest.mark.anyio
@pytest.mark.parametrize(
    "error",
    [
        LLMAuthenticationError(status_code=401),
        LLMQuotaExceededError(status_code=429),
        LLMModelNotFoundError(status_code=404),
        LLMInvalidRequestError(status_code=400),
        LLMTimeoutError(),
        LLMError(),
        LLMStructuredOutputError(raw_output="x"),
    ],
)
async def test_permanent_errors_are_never_retried(error: LLMError) -> None:
    inner = ScriptedClient(error, OK)
    client, clock = build(inner)

    with pytest.raises(type(error)) as caught:
        await client.complete(make_request())

    assert caught.value is error
    assert inner.script.calls == 1
    assert clock.sleeps == []


@pytest.mark.anyio
async def test_exhausted_retries_raise_the_last_error_with_the_attempt_count() -> None:
    last = LLMRateLimitError(status_code=429, detail="RateLimitError: still limited")
    inner = ScriptedClient(LLMRateLimitError(), LLMRateLimitError(), last)
    client, clock = build(inner, max_retries=2)

    with pytest.raises(LLMRateLimitError) as caught:
        await client.complete(make_request())

    assert caught.value is last
    assert inner.script.calls == 3
    assert len(clock.sleeps) == 2


@pytest.mark.anyio
async def test_backoff_grows_exponentially_with_jitter_and_is_capped() -> None:
    inner = ScriptedClient(LLMRateLimitError())
    client, clock = build(
        inner,
        max_retries=6,
        base_delay_seconds=1.0,
        multiplier=2.0,
        max_delay_seconds=10.0,
        max_total_seconds=None,
    )

    with pytest.raises(LLMRateLimitError):
        await client.complete(make_request())

    ceilings = [1.0, 2.0, 4.0, 8.0, 10.0, 10.0]
    assert len(clock.sleeps) == 6
    for delay, ceiling in zip(clock.sleeps, ceilings, strict=True):
        assert ceiling / 2 <= delay <= ceiling


@pytest.mark.anyio
async def test_retry_after_is_honoured_when_longer_than_the_backoff() -> None:
    inner = ScriptedClient(LLMRateLimitError(retry_after=7.5), OK)
    client, clock = build(inner, base_delay_seconds=1.0, max_delay_seconds=20.0)

    await client.complete(make_request())

    assert clock.sleeps == [7.5]


@pytest.mark.anyio
async def test_a_retry_after_beyond_the_maximum_delay_gives_up_instead_of_waiting() -> None:
    inner = ScriptedClient(LLMRateLimitError(retry_after=300), OK)
    client, clock = build(inner, max_delay_seconds=20.0)

    with pytest.raises(LLMRateLimitError):
        await client.complete(make_request())

    assert inner.script.calls == 1 and clock.sleeps == []


@pytest.mark.anyio
async def test_the_total_time_budget_stops_further_retries() -> None:
    inner = ScriptedClient(LLMRateLimitError(retry_after=8))
    client, clock = build(inner, max_retries=10, max_delay_seconds=20.0, max_total_seconds=20.0)

    with pytest.raises(LLMRateLimitError):
        await client.complete(make_request())

    assert clock.sleeps == [8.0, 8.0]
    assert inner.script.calls == 3


@pytest.mark.anyio
async def test_timeouts_are_retried_only_when_opted_in() -> None:
    inner = ScriptedClient(LLMTimeoutError(), OK)
    client, clock = build(inner, retry_timeouts=True)

    assert (await client.complete(make_request())).content == "ok"
    assert len(clock.sleeps) == 1


@pytest.mark.anyio
async def test_a_request_can_disable_retries() -> None:
    inner = ScriptedClient(LLMRateLimitError(), OK)
    client, clock = build(inner, max_retries=5)

    with pytest.raises(LLMRateLimitError):
        await client.complete(make_request(max_retries=0))

    assert inner.script.calls == 1 and clock.sleeps == []


@pytest.mark.anyio
async def test_a_request_can_raise_the_retry_limit_for_itself() -> None:
    inner = ScriptedClient(LLMRateLimitError(), LLMRateLimitError(), LLMRateLimitError(), OK)
    client, _ = build(inner, max_retries=0)

    assert (await client.complete(make_request(max_retries=3))).content == "ok"
    assert inner.script.calls == 4


@pytest.mark.anyio
async def test_structured_calls_are_retried_but_bad_output_is_not() -> None:
    structured = StructuredResponse[Answer](parsed=Answer(value=1), response=OK)
    flaky = ScriptedClient(LLMRateLimitError(), structured)
    client, clock = build(flaky)

    result = await client.complete_structured(make_request(), Answer)

    assert result.parsed == Answer(value=1) and len(clock.sleeps) == 1
    bad = LLMStructuredOutputError(raw_output="nope")
    client, clock = build(ScriptedClient(bad, structured))
    with pytest.raises(LLMStructuredOutputError):
        await client.complete_structured(make_request(), Answer)
    assert clock.sleeps == []


@pytest.mark.anyio
async def test_streams_retry_when_they_fail_before_the_first_chunk() -> None:
    inner = ScriptedClient([LLMRateLimitError()], [StreamChunk(delta="a"), StreamChunk(delta="b")])
    client, clock = build(inner)

    chunks = [chunk.delta async for chunk in client.stream(make_request())]

    assert chunks == ["a", "b"]
    assert inner.script.calls == 2 and len(clock.sleeps) == 1


@pytest.mark.anyio
async def test_streams_never_retry_after_output_was_delivered() -> None:
    inner = ScriptedClient([StreamChunk(delta="a"), LLMConnectionError()], [StreamChunk(delta="x")])
    client, clock = build(inner)
    received: list[str] = []

    with pytest.raises(LLMConnectionError):
        async for chunk in client.stream(make_request()):
            received.append(chunk.delta)

    assert received == ["a"]
    assert inner.script.calls == 1 and clock.sleeps == []


@pytest.mark.anyio
async def test_streams_stop_after_the_retry_limit() -> None:
    inner = ScriptedClient([LLMServiceError()])
    client, clock = build(inner, max_retries=2)

    with pytest.raises(LLMServiceError):
        async for _ in client.stream(make_request()):
            pass

    assert inner.script.calls == 3 and len(clock.sleeps) == 2


@pytest.mark.anyio
async def test_retries_are_logged_without_secrets(caplog: pytest.LogCaptureFixture) -> None:
    error = LLMRateLimitError(status_code=429, detail=f"RateLimitError: slow down for key {KEY}")
    client, _ = build(ScriptedClient(error, OK))

    with caplog.at_level(logging.DEBUG):
        await client.complete(make_request())

    records = [r for r in caplog.records if r.getMessage() == "LLM request will be retried"]
    assert len(records) == 1
    assert records[0].__dict__["error_type"] == "LLMRateLimitError"
    assert records[0].__dict__["status_code"] == 429
    assert KEY not in caplog.text


def test_policy_rejects_nonsensical_values() -> None:
    for bad in (
        {"max_retries": -1},
        {"multiplier": 0.5},
        {"max_delay_seconds": 0},
        {"max_retries": 11},
    ):
        with pytest.raises(ValueError):
            RetryPolicy(**bad)


def test_request_validates_retry_limits() -> None:
    with pytest.raises(ValueError):
        make_request(max_retries=-1)
    with pytest.raises(ValueError):
        make_request(max_retries=11)


def test_the_factory_builds_its_retry_policy_from_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.core.config import Settings
    from app.llm import factory

    settings = Settings(_env_file=None, llm_max_retries=4, llm_retry_base_delay_seconds=0.5)
    monkeypatch.setattr(factory, "get_settings", lambda: settings)
    factory.get_llm_client.cache_clear()
    try:
        client = factory.get_llm_client()
    finally:
        factory.get_llm_client.cache_clear()

    assert isinstance(client, RetryingLLMClient)
    assert client.policy.max_retries == 4
    assert client.policy.base_delay_seconds == 0.5


def test_retry_settings_load_from_the_environment_and_the_example_file(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from pathlib import Path

    from app.core.config import Settings

    monkeypatch.setenv("LLM_MAX_RETRIES", "5")
    monkeypatch.setenv("LLM_RETRY_BASE_DELAY_SECONDS", "0.25")
    from_env = Settings(_env_file=None)
    example = Path(__file__).resolve().parents[1] / ".env.example"
    monkeypatch.delenv("LLM_MAX_RETRIES")
    monkeypatch.delenv("LLM_RETRY_BASE_DELAY_SECONDS")
    from_file = Settings(_env_file=example)

    assert (from_env.llm_max_retries, from_env.llm_retry_base_delay_seconds) == (5, 0.25)
    assert (from_file.llm_max_retries, from_file.llm_retry_base_delay_seconds) == (2, 1.0)
    for bad in (
        {"llm_max_retries": -1},
        {"llm_max_retries": 11},
        {"llm_retry_base_delay_seconds": -1},
    ):
        with pytest.raises(ValueError):
            Settings(_env_file=None, **bad)
