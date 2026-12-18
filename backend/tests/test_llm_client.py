import logging
from collections.abc import AsyncGenerator, AsyncIterator
from types import SimpleNamespace
from typing import Any, cast

import httpx
import litellm
import pytest
from pydantic import BaseModel, ValidationError

from app.llm import (
    CompletionRequest,
    LiteLLMClient,
    LLMAuthenticationError,
    LLMClient,
    LLMConfig,
    LLMConnectionError,
    LLMError,
    LLMInvalidRequestError,
    LLMModelNotFoundError,
    LLMRateLimitError,
    LLMServiceError,
    LLMStructuredOutputError,
    LLMTimeoutError,
    Message,
    get_llm_client,
)

API_KEY = "gsk_unusualFormatKey1234567890abcdef"


class CityAnswer(BaseModel):
    city: str
    population: int


class Recorder:
    def __init__(self) -> None:
        self.calls: list[dict[str, Any]] = []
        self.mock_response: str = "ok"
        self.error: BaseException | None = None
        self.stream_factory: Any = None


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


@pytest.fixture
def recorder(monkeypatch: pytest.MonkeyPatch) -> Recorder:
    state = Recorder()
    real = litellm.acompletion

    async def fake(**kwargs: Any) -> Any:
        state.calls.append(kwargs)
        if state.error is not None:
            raise state.error
        if kwargs.get("stream") and state.stream_factory is not None:
            return state.stream_factory()
        return await real(**kwargs, mock_response=state.mock_response)

    monkeypatch.setattr(litellm, "acompletion", fake)
    return state


def make_request(**overrides: Any) -> CompletionRequest:
    config = LLMConfig(
        model=overrides.pop("model", "openai/gpt-4o-mini"),
        api_key=overrides.pop("api_key", API_KEY),
        api_base=overrides.pop("api_base", None),
        timeout_seconds=overrides.pop("timeout_seconds", 30.0),
    )
    return CompletionRequest(
        config=config,
        messages=[Message(role="system", content="Be brief."), Message(role="user", content="Hi")],
        **overrides,
    )


@pytest.mark.anyio
async def test_complete_returns_content_usage_and_model(recorder: Recorder) -> None:
    recorder.mock_response = "hello there"

    response = await LiteLLMClient().complete(make_request())

    assert response.content == "hello there"
    assert response.finish_reason == "stop"
    assert response.model == "gpt-4o-mini"
    assert response.usage.total_tokens > 0
    assert response.usage.total_tokens == (
        response.usage.prompt_tokens + response.usage.completion_tokens
    )


@pytest.mark.anyio
async def test_complete_forwards_request_options_to_litellm(recorder: Recorder) -> None:
    request = make_request(
        api_base="http://localhost:11434", temperature=0.2, max_tokens=256, timeout_seconds=12.5
    )

    await LiteLLMClient().complete(request)

    call = recorder.calls[0]
    assert call["model"] == "openai/gpt-4o-mini"
    assert call["messages"] == [
        {"role": "system", "content": "Be brief."},
        {"role": "user", "content": "Hi"},
    ]
    assert call["api_key"] == API_KEY
    assert call["api_base"] == "http://localhost:11434"
    assert call["temperature"] == 0.2
    assert call["max_tokens"] == 256
    assert call["timeout"] == 12.5
    assert call["num_retries"] == 0
    assert "stream" not in call
    assert "response_format" not in call


@pytest.mark.anyio
async def test_complete_omits_unset_options_for_keyless_local_models(recorder: Recorder) -> None:
    await LiteLLMClient().complete(make_request(api_key=None, model="ollama/llama3"))

    call = recorder.calls[0]
    for name in ("api_key", "api_base", "temperature", "max_tokens"):
        assert name not in call


@pytest.mark.anyio
async def test_complete_structured_parses_model_and_requests_schema(recorder: Recorder) -> None:
    recorder.mock_response = '{"city": "Paris", "population": 2100000}'

    result = await LiteLLMClient().complete_structured(make_request(), CityAnswer)

    assert result.parsed == CityAnswer(city="Paris", population=2100000)
    assert result.response.content == recorder.mock_response
    assert recorder.calls[0]["response_format"] is CityAnswer


@pytest.mark.anyio
@pytest.mark.parametrize(
    "content",
    [
        '```json\n{"city": "Oslo", "population": 700000}\n```',
        '```\n{"city": "Oslo", "population": 700000}\n```',
        'Sure! Here you go: {"city": "Oslo", "population": 700000} Hope that helps.',
        '  \n{"city": "Oslo", "population": 700000}\n  ',
    ],
)
async def test_complete_structured_tolerates_fences_and_surrounding_prose(
    recorder: Recorder, content: str
) -> None:
    recorder.mock_response = content

    result = await LiteLLMClient().complete_structured(make_request(), CityAnswer)

    assert result.parsed == CityAnswer(city="Oslo", population=700000)


@pytest.mark.anyio
@pytest.mark.parametrize(
    "content",
    ["not json at all", '{"city": "Oslo"}', '{"city": "Oslo", "population": "many"}', ""],
)
async def test_complete_structured_raises_with_raw_output_when_invalid(
    recorder: Recorder, content: str
) -> None:
    recorder.mock_response = content

    with pytest.raises(LLMStructuredOutputError) as caught:
        await LiteLLMClient().complete_structured(make_request(), CityAnswer)

    assert caught.value.raw_output == content
    assert caught.value.detail
    assert "Oslo" not in caught.value.detail
    assert caught.value.__cause__ is None


@pytest.mark.anyio
async def test_stream_yields_deltas_then_finish_and_usage(recorder: Recorder) -> None:
    recorder.mock_response = "streaming works fine"

    chunks = [chunk async for chunk in LiteLLMClient().stream(make_request())]

    assert "".join(chunk.delta for chunk in chunks) == "streaming works fine"
    assert [chunk.finish_reason for chunk in chunks if chunk.finish_reason] == ["stop"]
    usages = [chunk.usage for chunk in chunks if chunk.usage is not None]
    assert len(usages) == 1
    assert usages[0].total_tokens > 0
    call = recorder.calls[0]
    assert call["stream"] is True
    assert call["stream_options"] == {"include_usage": True}


@pytest.mark.anyio
async def test_stream_closes_provider_stream_when_consumer_stops_early(
    recorder: Recorder,
) -> None:
    closed: list[bool] = []

    class Stream:
        def __aiter__(self) -> AsyncIterator[Any]:
            return self._items()

        async def _items(self) -> AsyncIterator[Any]:
            for text in ("a", "b", "c"):
                yield SimpleNamespace(
                    choices=[
                        SimpleNamespace(delta=SimpleNamespace(content=text), finish_reason=None)
                    ],
                    usage=None,
                )

        async def aclose(self) -> None:
            closed.append(True)

    recorder.stream_factory = Stream

    iterator = cast(AsyncGenerator[Any, None], LiteLLMClient().stream(make_request()))
    first = await anext(iterator)
    await iterator.aclose()

    assert first.delta == "a"
    assert closed == [True]


@pytest.mark.anyio
async def test_stream_translates_errors_raised_mid_stream(recorder: Recorder) -> None:
    class BrokenStream:
        def __aiter__(self) -> AsyncIterator[Any]:
            return self._items()

        async def _items(self) -> AsyncIterator[Any]:
            yield SimpleNamespace(
                choices=[
                    SimpleNamespace(delta=SimpleNamespace(content="partial"), finish_reason=None)
                ],
                usage=None,
            )
            raise litellm.APIConnectionError(
                message=f"connection dropped for {API_KEY}", llm_provider="openai", model="m"
            )

    recorder.stream_factory = BrokenStream
    received: list[str] = []

    with pytest.raises(LLMConnectionError) as caught:
        async for chunk in LiteLLMClient().stream(make_request()):
            received.append(chunk.delta)

    assert received == ["partial"]
    assert API_KEY not in (caught.value.detail or "")


@pytest.mark.anyio
async def test_stream_translates_errors_raised_when_starting(recorder: Recorder) -> None:
    recorder.error = litellm.AuthenticationError(
        message="bad key", llm_provider="openai", model="gpt-4o-mini"
    )

    with pytest.raises(LLMAuthenticationError):
        async for _ in LiteLLMClient().stream(make_request()):
            pass


def _response(status_code: int) -> httpx.Response:
    return httpx.Response(status_code, request=httpx.Request("POST", "https://example.test"))


def _provider_error(cls: type[Exception], **extra: Any) -> Exception:
    return cls(message="provider said no", llm_provider="openai", model="gpt-4o-mini", **extra)


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (_provider_error(litellm.AuthenticationError), LLMAuthenticationError),
        (
            _provider_error(litellm.PermissionDeniedError, response=_response(403)),
            LLMAuthenticationError,
        ),
        (_provider_error(litellm.RateLimitError), LLMRateLimitError),
        (_provider_error(litellm.NotFoundError), LLMModelNotFoundError),
        (_provider_error(litellm.Timeout), LLMTimeoutError),
        (TimeoutError("took too long"), LLMTimeoutError),
        (_provider_error(litellm.APIConnectionError), LLMConnectionError),
        (_provider_error(litellm.BadRequestError), LLMInvalidRequestError),
        (_provider_error(litellm.ContextWindowExceededError), LLMInvalidRequestError),
        (_provider_error(litellm.InternalServerError), LLMServiceError),
        (_provider_error(litellm.ServiceUnavailableError), LLMServiceError),
        (_provider_error(litellm.BadGatewayError), LLMServiceError),
        (
            _provider_error(litellm.UnprocessableEntityError, response=_response(422)),
            LLMInvalidRequestError,
        ),
        (RuntimeError("something unexpected"), LLMError),
    ],
)
async def test_provider_errors_become_llm_errors(
    recorder: Recorder, error: Exception, expected: type[LLMError]
) -> None:
    recorder.error = error

    with pytest.raises(LLMError) as caught:
        await LiteLLMClient().complete(make_request())

    assert type(caught.value) is expected
    assert caught.value.message == expected.default_message
    assert caught.value.__cause__ is None
    assert caught.value.__suppress_context__ is True


@pytest.mark.anyio
async def test_error_keeps_status_code_and_scrubs_api_key(recorder: Recorder) -> None:
    recorder.error = litellm.AuthenticationError(
        message=f"Incorrect API key provided: {API_KEY}. Authorization: Bearer {API_KEY}",
        llm_provider="openai",
        model="gpt-4o-mini",
    )

    with pytest.raises(LLMAuthenticationError) as caught:
        await LiteLLMClient().complete(make_request())

    assert caught.value.status_code == 401
    assert caught.value.detail is not None
    assert caught.value.detail.startswith("AuthenticationError:")
    assert API_KEY not in caught.value.detail
    assert API_KEY not in str(caught.value)
    assert "[REDACTED]" in caught.value.detail


@pytest.mark.anyio
async def test_error_detail_is_truncated(recorder: Recorder) -> None:
    recorder.error = RuntimeError("x" * 5000)

    with pytest.raises(LLMError) as caught:
        await LiteLLMClient().complete(make_request())

    assert caught.value.detail is not None
    assert len(caught.value.detail) < 600


@pytest.mark.anyio
async def test_empty_provider_response_is_a_service_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def empty(**kwargs: Any) -> Any:
        return SimpleNamespace(choices=[], usage=None, model="m")

    monkeypatch.setattr(litellm, "acompletion", empty)

    with pytest.raises(LLMServiceError):
        await LiteLLMClient().complete(make_request())


@pytest.mark.anyio
async def test_api_key_never_reaches_logs_when_a_request_fails(
    recorder: Recorder, caplog: pytest.LogCaptureFixture
) -> None:
    recorder.error = litellm.AuthenticationError(
        message=f"invalid key {API_KEY}", llm_provider="openai", model="gpt-4o-mini"
    )
    logger = logging.getLogger("tests.llm")

    with caplog.at_level(logging.DEBUG):
        try:
            await LiteLLMClient().complete(make_request())
        except LLMError:
            logger.exception("llm call failed")

    assert API_KEY not in caplog.text


def test_api_key_is_hidden_from_repr_and_serialization() -> None:
    request = make_request()

    assert API_KEY not in repr(request)
    assert API_KEY not in str(request)
    assert API_KEY not in request.model_dump_json()
    assert API_KEY not in str(request.model_dump())
    assert request.config.api_key is not None
    assert request.config.api_key.get_secret_value() == API_KEY


@pytest.mark.parametrize(
    "overrides",
    [{"temperature": -0.1}, {"temperature": 2.5}, {"max_tokens": 0}, {"timeout_seconds": 0}],
)
def test_request_validation_rejects_bad_options(overrides: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        make_request(**overrides)


def test_request_requires_model_and_messages() -> None:
    with pytest.raises(ValidationError):
        LLMConfig(model="")
    with pytest.raises(ValidationError):
        CompletionRequest(config=LLMConfig(model="openai/gpt-4o-mini"), messages=[])


def test_get_llm_client_returns_a_cached_litellm_client() -> None:
    client: LLMClient = get_llm_client()

    assert isinstance(client, LiteLLMClient)
    assert get_llm_client() is client


def test_library_loggers_use_the_root_handlers_so_redaction_applies() -> None:
    LiteLLMClient()

    for name in ("LiteLLM", "LiteLLM Router", "LiteLLM Proxy"):
        library_logger = logging.getLogger(name)
        assert library_logger.handlers == []
        assert library_logger.propagate is True
