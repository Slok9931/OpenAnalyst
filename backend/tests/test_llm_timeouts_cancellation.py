import asyncio
import time
from collections.abc import AsyncGenerator, AsyncIterator
from types import SimpleNamespace
from typing import Any, cast

import httpx
import litellm
import pytest
from fastapi.testclient import TestClient
from pydantic import BaseModel, SecretStr

from app.api.v1 import providers as providers_module
from app.core.config import Settings, get_settings
from app.llm import (
    CompletionRequest,
    CompletionResponse,
    LiteLLMClient,
    LLMAuthenticationError,
    LLMCancelledError,
    LLMConfig,
    LLMInvalidRequestError,
    LLMRateLimitError,
    LLMTimeoutError,
    Message,
    RetryingLLMClient,
    RetryPolicy,
    StreamChunk,
    StructuredResponse,
    run_cancellable,
)
from app.llm import litellm_client as adapter
from app.llm.factory import get_llm_client
from app.main import app

KEY = "gsk_timeoutTestKey1234567890abcdefXYZ"


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture(autouse=True)
def no_grace(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(adapter, "TIMEOUT_GRACE_SECONDS", 0.0)


BOUND_SECONDS = 8.0


async def bounded(awaitable: Any) -> Any:
    return await asyncio.wait_for(awaitable, BOUND_SECONDS)


async def drain(stream: AsyncIterator[StreamChunk], into: list[str] | None = None) -> None:
    async for chunk in stream:
        if into is not None:
            into.append(chunk.delta)


def make_request(timeout: float = 0.2, **overrides: Any) -> CompletionRequest:
    return CompletionRequest(
        config=LLMConfig(
            model="openai/gpt-4o-mini", api_key=SecretStr(KEY), timeout_seconds=timeout
        ),
        messages=[Message(role="user", content="hi")],
        **overrides,
    )


def text_chunk(text: str) -> SimpleNamespace:
    return SimpleNamespace(
        choices=[SimpleNamespace(delta=SimpleNamespace(content=text), finish_reason=None)],
        usage=None,
    )


class TrackedStream:
    def __init__(self, delays: list[float], block_at: int | None = None) -> None:
        self.delays = delays
        self.block_at = block_at
        self.closed = False
        self.yielded = 0

    def __aiter__(self) -> AsyncIterator[Any]:
        return self._items()

    async def _items(self) -> AsyncIterator[Any]:
        for index, delay in enumerate(self.delays):
            if index == self.block_at:
                await asyncio.sleep(3600)
            await asyncio.sleep(delay)
            self.yielded += 1
            yield text_chunk(f"c{index}")

    async def aclose(self) -> None:
        self.closed = True


def install(monkeypatch: pytest.MonkeyPatch, handler: Any) -> None:
    monkeypatch.setattr(litellm, "acompletion", handler)


@pytest.mark.anyio
async def test_a_hanging_call_is_cut_off_at_the_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    async def hang(**kwargs: Any) -> Any:
        await asyncio.sleep(3600)

    install(monkeypatch, hang)
    started = time.perf_counter()

    with pytest.raises(LLMTimeoutError) as caught:
        await bounded(LiteLLMClient().complete(make_request(timeout=0.15)))

    assert 0.1 < time.perf_counter() - started < 2
    assert KEY not in (caught.value.detail or "")
    assert caught.value.__cause__ is None


@pytest.mark.anyio
async def test_a_hanging_structured_call_times_out_too(monkeypatch: pytest.MonkeyPatch) -> None:
    class Out(BaseModel):
        a: int

    async def hang(**kwargs: Any) -> Any:
        await asyncio.sleep(3600)

    install(monkeypatch, hang)

    with pytest.raises(LLMTimeoutError):
        await bounded(LiteLLMClient().complete_structured(make_request(timeout=0.1), Out))


@pytest.mark.anyio
async def test_a_stream_that_never_starts_times_out(monkeypatch: pytest.MonkeyPatch) -> None:
    async def hang(**kwargs: Any) -> Any:
        await asyncio.sleep(3600)

    install(monkeypatch, hang)

    with pytest.raises(LLMTimeoutError):
        await bounded(drain(LiteLLMClient().stream(make_request(timeout=0.1))))


@pytest.mark.anyio
async def test_a_stalled_stream_times_out_after_delivering_what_it_had(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stream = TrackedStream([0.0, 0.0, 0.0], block_at=2)

    async def handler(**kwargs: Any) -> Any:
        return stream

    install(monkeypatch, handler)
    received: list[str] = []

    with pytest.raises(LLMTimeoutError):
        await bounded(drain(LiteLLMClient().stream(make_request(timeout=0.15)), received))

    assert received == ["c0", "c1"]
    assert stream.closed is True


@pytest.mark.anyio
async def test_a_slow_but_steady_stream_is_not_cut_off_by_the_idle_timeout(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stream = TrackedStream([0.06] * 6)

    async def handler(**kwargs: Any) -> Any:
        return stream

    install(monkeypatch, handler)

    chunks = [c.delta async for c in LiteLLMClient().stream(make_request(timeout=0.2)) if c.delta]

    assert chunks == [f"c{i}" for i in range(6)]


@pytest.mark.anyio
async def test_cancelling_a_call_cancels_the_provider_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    state = {"started": asyncio.Event(), "cancelled": False}

    async def slow(**kwargs: Any) -> Any:
        state["started"].set()
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            state["cancelled"] = True
            raise

    install(monkeypatch, slow)
    task = asyncio.create_task(LiteLLMClient().complete(make_request(timeout=60)))
    await state["started"].wait()

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert task.cancelled() and state["cancelled"] is True


@pytest.mark.anyio
async def test_cancelling_during_a_retry_wait_stops_without_another_attempt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    attempts = {"count": 0}

    async def limited(**kwargs: Any) -> Any:
        attempts["count"] += 1
        raise litellm.RateLimitError(message="slow down", llm_provider="openai", model="m")

    install(monkeypatch, limited)
    client = RetryingLLMClient(
        LiteLLMClient(), RetryPolicy(max_retries=5, base_delay_seconds=30, max_delay_seconds=30)
    )
    task = asyncio.create_task(client.complete(make_request(timeout=5)))
    await asyncio.sleep(0.1)

    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert attempts["count"] == 1


@pytest.mark.anyio
async def test_cancelling_a_stream_closes_the_provider_stream(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stream = TrackedStream([0.0, 0.0, 0.0], block_at=1)

    async def handler(**kwargs: Any) -> Any:
        return stream

    install(monkeypatch, handler)
    got_first = asyncio.Event()
    received: list[StreamChunk] = []

    async def consume() -> None:
        async for chunk in LiteLLMClient().stream(make_request(timeout=60)):
            received.append(chunk)
            got_first.set()

    task = asyncio.create_task(consume())
    await got_first.wait()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert stream.closed is True
    assert [c.delta for c in received] == ["c0"]
    assert all(c.usage is None for c in received)


@pytest.mark.anyio
async def test_stopping_early_through_the_retry_wrapper_still_closes_the_provider_stream(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stream = TrackedStream([0.0] * 5)

    async def handler(**kwargs: Any) -> Any:
        return stream

    install(monkeypatch, handler)
    iterator = cast(
        AsyncGenerator[StreamChunk, None],
        RetryingLLMClient(LiteLLMClient()).stream(make_request()),
    )

    first = await anext(iterator)
    await iterator.aclose()

    assert first.delta == "c0"
    assert stream.closed is True


class Flag:
    def __init__(self, value: bool = False) -> None:
        self.value = value
        self.polls = 0

    async def __call__(self) -> bool:
        self.polls += 1
        return self.value


@pytest.mark.anyio
async def test_run_cancellable_returns_the_result_when_nothing_cancels() -> None:
    async def work() -> str:
        await asyncio.sleep(0.05)
        return "done"

    assert await run_cancellable(work(), Flag(False), poll_interval=0.01) == "done"


@pytest.mark.anyio
async def test_run_cancellable_stops_the_work_when_the_client_disconnects() -> None:
    state = {"cancelled": False}
    flag = Flag(False)

    async def work() -> str:
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            state["cancelled"] = True
            raise
        return "never"

    async def disconnect_soon() -> None:
        await asyncio.sleep(0.05)
        flag.value = True

    helper = asyncio.create_task(disconnect_soon())
    started = time.perf_counter()

    with pytest.raises(LLMCancelledError):
        await run_cancellable(work(), flag, poll_interval=0.01)

    await helper
    assert state["cancelled"] is True
    assert time.perf_counter() - started < 2


@pytest.mark.anyio
async def test_run_cancellable_propagates_work_errors_unchanged() -> None:
    async def work() -> None:
        raise LLMRateLimitError(status_code=429)

    with pytest.raises(LLMRateLimitError):
        await run_cancellable(work(), Flag(False), poll_interval=0.01)


@pytest.mark.anyio
async def test_run_cancellable_cancels_the_work_when_the_caller_is_cancelled() -> None:
    state = {"cancelled": False, "started": asyncio.Event()}

    async def work() -> None:
        state["started"].set()
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            state["cancelled"] = True
            raise

    task = asyncio.create_task(run_cancellable(work(), Flag(False), poll_interval=0.01))
    await state["started"].wait()
    task.cancel()

    with pytest.raises(asyncio.CancelledError):
        await task
    await asyncio.sleep(0.05)

    assert state["cancelled"] is True


@pytest.mark.anyio
async def test_run_cancellable_cleans_up_when_the_disconnect_check_fails() -> None:
    state = {"cancelled": False}

    async def work() -> None:
        try:
            await asyncio.sleep(3600)
        except asyncio.CancelledError:
            state["cancelled"] = True
            raise

    async def broken() -> bool:
        raise RuntimeError("receive failed")

    with pytest.raises(RuntimeError):
        await run_cancellable(work(), broken, poll_interval=0.01)
    await asyncio.sleep(0.05)

    assert state["cancelled"] is True


def rate_limit_with_headers(headers: dict[str, str], message: str = "slow down") -> Exception:
    response = httpx.Response(
        429, headers=headers, request=httpx.Request("POST", "https://example.test")
    )
    return litellm.RateLimitError(
        message=message, llm_provider="openai", model="m", response=response
    )


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (rate_limit_with_headers({"retry-after": "3"}), 3.0),
        (rate_limit_with_headers({"retry-after": "2.5"}), 2.5),
        (rate_limit_with_headers({"retry-after-ms": "1500"}), 1.5),
        (rate_limit_with_headers({"retry-after": "99999"}), 600.0),
        (rate_limit_with_headers({"retry-after": "soon"}), None),
        (rate_limit_with_headers({"retry-after": "-5"}), None),
        (rate_limit_with_headers({}, "Rate limit reached. Please try again in 6.4s."), 6.4),
        (rate_limit_with_headers({}, "Please try again in 250ms"), 0.25),
        (rate_limit_with_headers({}, "Try again in 20 seconds"), 20.0),
        (rate_limit_with_headers({}, "no hint here"), None),
    ],
)
async def test_retry_after_is_extracted_from_headers_or_messages(
    monkeypatch: pytest.MonkeyPatch, error: Exception, expected: float | None
) -> None:
    async def fail(**kwargs: Any) -> Any:
        raise error

    install(monkeypatch, fail)

    with pytest.raises(LLMRateLimitError) as caught:
        await LiteLLMClient().complete(make_request())

    assert caught.value.retry_after == expected


@pytest.mark.anyio
async def test_the_real_adapter_and_retry_wrapper_wait_for_retry_after(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = {"count": 0}
    real = litellm.acompletion

    async def flaky(**kwargs: Any) -> Any:
        calls["count"] += 1
        if calls["count"] == 1:
            raise rate_limit_with_headers({"retry-after": "4"})
        return await real(**kwargs, mock_response="ok")

    install(monkeypatch, flaky)
    slept: list[float] = []

    async def record_sleep(seconds: float) -> None:
        slept.append(seconds)

    client = RetryingLLMClient(LiteLLMClient(), RetryPolicy(), sleep=record_sleep)

    response = await client.complete(make_request(timeout=10))

    assert response.content == "ok" and slept == [4.0] and calls["count"] == 2


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (
            litellm.BadRequestError(
                message="GeminiException - API key not valid. Please pass a valid API key.",
                llm_provider="gemini",
                model="m",
            ),
            LLMAuthenticationError,
        ),
        (
            litellm.InternalServerError(
                message="AnthropicException - invalid x-api-key",
                llm_provider="anthropic",
                model="m",
            ),
            LLMAuthenticationError,
        ),
        (
            litellm.BadRequestError(
                message="OpenAIException - Incorrect API key provided",
                llm_provider="openai",
                model="m",
            ),
            LLMAuthenticationError,
        ),
        (
            litellm.BadRequestError(
                message="max_tokens must be positive", llm_provider="openai", model="m"
            ),
            LLMInvalidRequestError,
        ),
    ],
)
async def test_invalid_key_messages_are_recognised_even_without_a_401(
    monkeypatch: pytest.MonkeyPatch, error: Exception, expected: type[Exception]
) -> None:
    async def fail(**kwargs: Any) -> Any:
        raise error

    install(monkeypatch, fail)

    with pytest.raises(expected) as caught:
        await LiteLLMClient().complete(make_request())

    assert type(caught.value) is expected


class CapturingClient:
    def __init__(self) -> None:
        self.requests: list[CompletionRequest] = []

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        self.requests.append(request)
        return CompletionResponse(content="ok", model="m")

    async def complete_structured(
        self, request: CompletionRequest, schema: Any
    ) -> StructuredResponse[Any]:
        raise NotImplementedError

    def stream(self, request: CompletionRequest) -> AsyncIterator[StreamChunk]:
        raise NotImplementedError


def register(client: TestClient) -> dict[str, str]:
    response = client.post(
        "/api/v1/auth/register",
        json={"email": "cancel@example.com", "password": "a-strong-password"},
    )
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_the_connection_test_never_retries(client: TestClient) -> None:
    capture = CapturingClient()
    app.dependency_overrides[get_llm_client] = lambda: capture
    app.dependency_overrides[get_settings] = lambda: Settings(_env_file=None)
    headers = register(client)

    client.post(
        "/api/v1/providers/test",
        json={"provider": "groq", "model": "m", "api_key": KEY},
        headers=headers,
    )

    assert capture.requests[0].max_retries == 0


def test_a_disconnected_client_gets_a_499_and_nothing_is_recorded(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    capture = CapturingClient()
    app.dependency_overrides[get_llm_client] = lambda: capture
    app.dependency_overrides[get_settings] = lambda: Settings(_env_file=None)

    async def disconnected(awaitable: Any, is_cancelled: Any, *args: Any) -> Any:
        awaitable.close()
        raise LLMCancelledError()

    monkeypatch.setattr(providers_module, "run_cancellable", disconnected)
    headers = register(client)

    response = client.post(
        "/api/v1/providers/test",
        json={"provider": "groq", "model": "m", "api_key": KEY},
        headers=headers,
    )

    assert response.status_code == 499
    assert KEY not in response.text
    usage = client.get("/api/v1/usage/summary", headers=headers).json()
    assert usage["totals"]["calls"] == 0
