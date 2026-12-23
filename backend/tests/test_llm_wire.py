import asyncio
import socket
import time
from collections.abc import Iterator

import pytest
from pydantic import BaseModel

from app.llm import (
    CompletionRequest,
    LiteLLMClient,
    LLMAuthenticationError,
    LLMConnectionError,
    LLMError,
    LLMModelNotFoundError,
    LLMQuotaExceededError,
    LLMRateLimitError,
    LLMServiceError,
    LLMTimeoutError,
    Message,
    RetryingLLMClient,
    RetryPolicy,
    build_llm_config,
)
from tests.support.fake_openai_server import CHAT_PATH, FakeOpenAIServer, Reply

KEY = "gsk_wireTestKey1234567890abcdefXYZ"
FAST = RetryPolicy(max_retries=2, base_delay_seconds=0.01, max_delay_seconds=0.05)


class City(BaseModel):
    city: str
    population: int


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def server() -> Iterator[FakeOpenAIServer]:
    instance = FakeOpenAIServer().start()
    yield instance
    instance.stop()


def request_for(
    server: FakeOpenAIServer, timeout: float = 5.0, **overrides: object
) -> CompletionRequest:
    config = build_llm_config(
        "openai_compatible",
        "wire-model",
        api_key=KEY,
        api_base=server.base_url,
        timeout_seconds=timeout,
    )
    return CompletionRequest(
        config=config, messages=[Message(role="user", content="How many rows?")], **overrides
    )


def client(policy: RetryPolicy = FAST) -> RetryingLLMClient:
    return RetryingLLMClient(LiteLLMClient(), policy)


@pytest.mark.anyio
async def test_a_plain_completion_over_real_http(server: FakeOpenAIServer) -> None:
    server.default = Reply(content="There are 42 rows.")

    response = await client().complete(request_for(server, temperature=0.1, max_tokens=50))

    assert response.content == "There are 42 rows."
    assert response.usage.total_tokens == 11 and response.usage.estimated is False
    sent = server.requests[0]
    assert sent.path == CHAT_PATH
    assert sent.headers["authorization"] == f"Bearer {KEY}"
    assert sent.body["model"] == "wire-model"
    assert sent.body["temperature"] == 0.1 and sent.body["max_tokens"] == 50
    assert sent.body["messages"] == [{"role": "user", "content": "How many rows?"}]


@pytest.mark.anyio
async def test_structured_output_sends_a_schema_and_parses_fenced_json(
    server: FakeOpenAIServer,
) -> None:
    server.default = Reply(content='```json\n{"city": "Oslo", "population": 700000}\n```')

    result = await client().complete_structured(request_for(server), City)

    assert result.parsed == City(city="Oslo", population=700000)
    assert "response_format" in server.requests[0].body


@pytest.mark.anyio
async def test_streaming_over_real_sse_with_reported_usage(server: FakeOpenAIServer) -> None:
    server.default = Reply(stream_pieces=["Hel", "lo ", "wor", "ld"])

    chunks = [chunk async for chunk in client().stream(request_for(server))]

    assert "".join(chunk.delta for chunk in chunks) == "Hello world"
    assert [c.finish_reason for c in chunks if c.finish_reason] == ["stop"]
    usages = [c.usage for c in chunks if c.usage]
    assert len(usages) == 1 and usages[0].total_tokens == 11 and usages[0].estimated is False
    assert server.requests[0].body["stream"] is True


@pytest.mark.anyio
async def test_streaming_without_server_usage_gets_an_estimate(server: FakeOpenAIServer) -> None:
    server.default = Reply(stream_pieces=["There ", "are 42 ", "rows."], usage=None)

    chunks = [chunk async for chunk in client().stream(request_for(server))]

    usages = [c.usage for c in chunks if c.usage]
    assert len(usages) == 1 and usages[0].estimated is True and usages[0].total_tokens > 0


@pytest.mark.anyio
async def test_missing_usage_in_a_plain_completion_is_estimated(server: FakeOpenAIServer) -> None:
    server.default = Reply(content="There are 42 rows.", usage=None)

    response = await client().complete(request_for(server))

    assert response.usage.estimated is True and response.usage.total_tokens > 0


@pytest.mark.anyio
async def test_a_rate_limit_is_retried_and_retry_after_is_respected(
    server: FakeOpenAIServer,
) -> None:
    server.enqueue(Reply.error(429, "Rate limit reached", "rate_limit_exceeded", retry_after="0.2"))
    policy = RetryPolicy(max_retries=2, base_delay_seconds=0.01, max_delay_seconds=2.0)
    started = time.perf_counter()

    response = await client(policy).complete(request_for(server))

    assert response.content == "ok"
    assert len(server.requests) == 2
    assert time.perf_counter() - started >= 0.2


@pytest.mark.anyio
async def test_server_errors_are_retried_then_succeed(server: FakeOpenAIServer) -> None:
    server.enqueue(Reply.error(500, "boom"), Reply.error(503, "overloaded"))

    response = await client().complete(request_for(server))

    assert response.content == "ok" and len(server.requests) == 3


@pytest.mark.anyio
async def test_a_persistent_outage_makes_exactly_retries_plus_one_attempts(
    server: FakeOpenAIServer,
) -> None:
    server.default = Reply.error(503, "overloaded")

    with pytest.raises(LLMServiceError):
        await client().complete(request_for(server))

    assert len(server.requests) == 3


@pytest.mark.anyio
async def test_an_empty_account_is_not_retried(server: FakeOpenAIServer) -> None:
    server.default = Reply.error(
        429, "You exceeded your current quota, please check your plan.", "insufficient_quota"
    )

    with pytest.raises(LLMQuotaExceededError):
        await client().complete(request_for(server))

    assert len(server.requests) == 1


@pytest.mark.anyio
async def test_a_bad_key_is_a_single_clear_failure_that_never_echoes_the_key(
    server: FakeOpenAIServer,
) -> None:
    server.default = Reply.error(401, f"Incorrect API key provided: {KEY}", "invalid_api_key")

    with pytest.raises(LLMAuthenticationError) as caught:
        await client().complete(request_for(server))

    assert len(server.requests) == 1
    assert KEY not in str(caught.value) and KEY not in (caught.value.detail or "")
    assert caught.value.message == "The provider rejected the API key"


@pytest.mark.anyio
async def test_a_missing_model_is_not_retried(server: FakeOpenAIServer) -> None:
    server.default = Reply.error(404, "The model `wire-model` does not exist", "model_not_found")

    with pytest.raises(LLMModelNotFoundError):
        await client().complete(request_for(server))

    assert len(server.requests) == 1


@pytest.mark.anyio
async def test_a_slow_server_hits_the_timeout_and_is_not_retried_by_default(
    server: FakeOpenAIServer,
) -> None:
    server.default = Reply(delay=3.0)
    started = time.perf_counter()

    with pytest.raises(LLMTimeoutError):
        await asyncio.wait_for(client().complete(request_for(server, timeout=0.3)), 8)

    assert time.perf_counter() - started < 2.5
    assert len(server.requests) == 1


@pytest.mark.anyio
async def test_timeouts_can_be_retried_when_the_policy_allows_it(
    server: FakeOpenAIServer,
) -> None:
    server.enqueue(Reply(delay=2.0))
    policy = RetryPolicy(max_retries=1, base_delay_seconds=0.01, retry_timeouts=True)

    response = await client(policy).complete(request_for(server, timeout=0.3))

    assert response.content == "ok" and len(server.requests) == 2


def closed_port() -> int:
    sock = socket.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port


@pytest.mark.anyio
async def test_a_refused_connection_is_a_retried_network_error() -> None:
    config = build_llm_config(
        "openai_compatible", "m", api_base=f"http://127.0.0.1:{closed_port()}/v1", timeout_seconds=3
    )
    request = CompletionRequest(config=config, messages=[Message(role="user", content="hi")])
    sleeps: list[float] = []

    async def record(seconds: float) -> None:
        sleeps.append(seconds)

    with pytest.raises(LLMConnectionError):
        await RetryingLLMClient(LiteLLMClient(), FAST, sleep=record).complete(request)

    assert len(sleeps) == 2


@pytest.mark.anyio
async def test_a_stream_that_fails_before_any_output_is_retried(server: FakeOpenAIServer) -> None:
    server.enqueue(Reply.error(429, "Rate limit reached", "rate_limit_exceeded"))
    server.default = Reply(stream_pieces=["o", "k"])

    chunks = [chunk async for chunk in client().stream(request_for(server))]

    assert "".join(c.delta for c in chunks) == "ok" and len(server.requests) == 2


@pytest.mark.anyio
async def test_a_connection_dropped_mid_stream_is_an_error_and_never_replays(
    server: FakeOpenAIServer,
) -> None:
    server.default = Reply(stream_pieces=["a", "b", "c", "d"], drop_after=2)
    received: list[str] = []

    with pytest.raises(LLMError):
        async for chunk in client().stream(request_for(server)):
            received.append(chunk.delta)

    assert received == ["a", "b"]
    assert len(server.requests) == 1


@pytest.mark.anyio
async def test_a_stalled_stream_times_out_after_the_idle_period(server: FakeOpenAIServer) -> None:
    server.default = Reply(stream_pieces=["a", "b", "c"], stall_after=1)
    received: list[str] = []

    async def consume() -> None:
        async for chunk in client().stream(request_for(server, timeout=0.4)):
            received.append(chunk.delta)

    with pytest.raises(LLMTimeoutError):
        await asyncio.wait_for(consume(), 8)

    assert received == ["a"]


@pytest.mark.anyio
async def test_cancelling_mid_stream_closes_the_connection_to_the_provider(
    server: FakeOpenAIServer,
) -> None:
    server.default = Reply(stream_pieces=list("x" * 200), stream_delay=0.05)
    first = asyncio.Event()

    async def consume() -> None:
        async for chunk in client().stream(request_for(server, timeout=30)):
            if chunk.delta:
                first.set()

    task = asyncio.create_task(consume())
    await asyncio.wait_for(first.wait(), timeout=10)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert await asyncio.to_thread(server.client_disconnected.wait, 5) is True


@pytest.mark.anyio
async def test_the_rate_limit_error_text_never_leaks_the_key_to_callers(
    server: FakeOpenAIServer,
) -> None:
    server.default = Reply.error(429, f"Rate limited for key {KEY}", "rate_limit_exceeded")

    with pytest.raises(LLMRateLimitError) as caught:
        await client(RetryPolicy(max_retries=1, base_delay_seconds=0.01)).complete(
            request_for(server)
        )

    assert KEY not in repr(caught.value) and KEY not in (caught.value.detail or "")


@pytest.mark.anyio
async def test_a_retry_after_longer_than_the_policy_maximum_fails_fast(
    server: FakeOpenAIServer,
) -> None:
    server.default = Reply.error(429, "Rate limit reached", "rate_limit_exceeded", retry_after="30")
    started = time.perf_counter()

    with pytest.raises(LLMRateLimitError):
        await client().complete(request_for(server))

    assert len(server.requests) == 1 and time.perf_counter() - started < 3


@pytest.mark.anyio
async def test_llama_named_models_stream_quickly_without_downloading_a_tokenizer(
    server: FakeOpenAIServer,
) -> None:
    server.default = Reply(stream_pieces=["There ", "are 42 ", "rows."], usage=None)
    config = build_llm_config(
        "openai_compatible", "llama-3.1-8b-instant", api_base=server.base_url, timeout_seconds=30
    )
    request = CompletionRequest(config=config, messages=[Message(role="user", content="hi")])
    started = time.perf_counter()

    chunks = [chunk async for chunk in client().stream(request)]

    assert time.perf_counter() - started < 10
    usages = [c.usage for c in chunks if c.usage]
    assert len(usages) == 1 and usages[0].estimated is True


def test_the_adapter_turns_off_litellms_own_token_counter() -> None:
    import litellm

    LiteLLMClient()

    assert litellm.disable_token_counter is True


@pytest.mark.anyio
async def test_a_tool_constrained_reply_returns_the_arguments(server: FakeOpenAIServer) -> None:
    server.default = Reply(tool_arguments='{"city": "Oslo", "population": 1}')

    response = await client().complete(
        request_for(server, reply_schema=City, reply_via="tool", max_tokens=50)
    )

    assert response.content == '{"city": "Oslo", "population": 1}'
    body = server.requests[0].body
    assert body["tool_choice"]["function"]["name"] == body["tools"][0]["function"]["name"]
    assert "city" in body["tools"][0]["function"]["parameters"]["properties"]
    assert "response_format" not in body


@pytest.mark.anyio
async def test_a_schema_constrained_reply_sends_the_schema(server: FakeOpenAIServer) -> None:
    server.default = Reply(content='{"city": "Oslo", "population": 1}')

    await client().complete(request_for(server, reply_schema=City))

    sent = server.requests[0].body["response_format"]
    assert sent["type"] == "json_schema" and "tools" not in server.requests[0].body


@pytest.mark.anyio
async def test_a_model_that_rejects_the_temperature_is_asked_without_it(
    server: FakeOpenAIServer,
) -> None:
    server.enqueue(Reply.error(400, "Unsupported value: 'temperature' does not support 0"))
    request = request_for(server)
    config = request.config.model_copy(update={"temperature": 0.0})

    response = await client().complete(request.model_copy(update={"config": config}))

    assert response.content == "ok"
    assert server.requests[0].body["temperature"] == 0.0
    assert "temperature" not in server.requests[1].body
