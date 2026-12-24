import asyncio
import logging
import re
from collections.abc import AsyncIterator, Iterator, Sequence
from contextlib import contextmanager
from typing import Any, TypeVar

import litellm
from litellm import exceptions as litellm_errors
from pydantic import BaseModel, ValidationError

from app.core.logging_config import redact_secrets
from app.llm.errors import (
    LLMAuthenticationError,
    LLMConnectionError,
    LLMError,
    LLMInvalidRequestError,
    LLMModelNotFoundError,
    LLMQuotaExceededError,
    LLMRateLimitError,
    LLMServiceError,
    LLMStructuredOutputError,
    LLMTimeoutError,
)
from app.llm.litellm_tokens import estimate_usage
from app.llm.types import (
    CompletionRequest,
    CompletionResponse,
    StreamChunk,
    StructuredResponse,
    Usage,
)

T = TypeVar("T", bound=BaseModel)

MAX_DETAIL_CHARS = 500
LIBRARY_LOGGER_NAMES = ("LiteLLM", "LiteLLM Router", "LiteLLM Proxy")
REDACTED = "[REDACTED]"
REPLY_TOOL = "reply"

TIMEOUT_GRACE_SECONDS = 1.0
RETRY_AFTER_MAX_SECONDS = 600.0
AUTH_MARKERS = (
    "api key not valid",
    "invalid api key",
    "incorrect api key",
    "invalid_api_key",
    "api_key_invalid",
    "invalid x-api-key",
    "no auth credentials",
    "invalid authentication",
    "authentication_error",
)
QUOTA_STATUS_CODES = (400, 402, 403, 429)
QUOTA_MARKERS = (
    "insufficient_quota",
    "insufficient quota",
    "exceeded your current quota",
    "credit balance",
    "insufficient credit",
    "insufficient funds",
    "out of credits",
    "billing hard limit",
)
CONNECTION_MARKERS = (
    "connection error",
    "connection refused",
    "connecterror",
    "all connection attempts failed",
    "name or service not known",
    "temporary failure in name resolution",
    "getaddrinfo",
    "network is unreachable",
    "nodename nor servname",
)
MODEL_MISSING_MARKERS = (
    "model_not_found",
    "does not exist",
    "not found",
    "unknown model",
    "invalid model",
    "not a valid model",
    "no such model",
)

_RETRY_IN_TEXT = re.compile(
    r"try again in\s+(\d+(?:\.\d+)?)\s*(ms|s|sec|secs|seconds?)?", re.IGNORECASE
)
_FENCE = re.compile(r"^```[A-Za-z0-9_-]*\s*(.*?)\s*```$", re.DOTALL)

_ERROR_TRANSLATIONS: tuple[tuple[type[BaseException], type[LLMError]], ...] = (
    (TimeoutError, LLMTimeoutError),
    (litellm_errors.Timeout, LLMTimeoutError),
    (litellm_errors.PaymentRequiredError, LLMQuotaExceededError),
    (litellm_errors.AuthenticationError, LLMAuthenticationError),
    (litellm_errors.PermissionDeniedError, LLMAuthenticationError),
    (litellm_errors.RateLimitError, LLMRateLimitError),
    (litellm_errors.NotFoundError, LLMModelNotFoundError),
    (litellm_errors.APIConnectionError, LLMConnectionError),
    (litellm_errors.BadRequestError, LLMInvalidRequestError),
    (litellm_errors.InternalServerError, LLMServiceError),
    (litellm_errors.ServiceUnavailableError, LLMServiceError),
    (litellm_errors.APIError, LLMServiceError),
)


def _secrets(request: CompletionRequest) -> list[str]:
    key = request.config.api_key
    return [key.get_secret_value()] if key is not None else []


def _scrub(text: str, secrets: Sequence[str]) -> str:
    for secret in secrets:
        if secret:
            text = text.replace(secret, REDACTED)
    return redact_secrets(text)[:MAX_DETAIL_CHARS]


def _error_type_for_status(status_code: int | None) -> type[LLMError]:
    if status_code is None:
        return LLMError
    if status_code == 402:
        return LLMQuotaExceededError
    if status_code in (401, 403):
        return LLMAuthenticationError
    if status_code == 404:
        return LLMModelNotFoundError
    if status_code in (408, 504):
        return LLMTimeoutError
    if status_code == 429:
        return LLMRateLimitError
    if status_code >= 500:
        return LLMServiceError
    if status_code >= 400:
        return LLMInvalidRequestError
    return LLMError


def _contains_any(text: str, markers: Sequence[str]) -> bool:
    lowered = text.lower()
    return any(marker in lowered for marker in markers)


def _refine_error_type(
    error_type: type[LLMError], status_code: int | None, text: str
) -> type[LLMError]:
    if status_code == 402:
        return LLMQuotaExceededError
    maybe_quota = error_type is LLMRateLimitError or status_code in QUOTA_STATUS_CODES
    if maybe_quota and _contains_any(text, QUOTA_MARKERS):
        return LLMQuotaExceededError
    unclassified = error_type in (LLMServiceError, LLMError)
    if error_type in (LLMInvalidRequestError, LLMServiceError, LLMError) and _contains_any(
        text, AUTH_MARKERS
    ):
        return LLMAuthenticationError
    if unclassified and _contains_any(text, CONNECTION_MARKERS):
        return LLMConnectionError
    mentions_model = error_type is LLMInvalidRequestError and "model" in text.lower()
    if mentions_model and _contains_any(text, MODEL_MISSING_MARKERS):
        return LLMModelNotFoundError
    return error_type


def _parse_seconds(value: Any) -> float | None:
    try:
        seconds = float(value)
    except (TypeError, ValueError):
        return None
    return seconds if seconds >= 0 else None


def _retry_after_seconds(exc: BaseException, text: str) -> float | None:
    headers = getattr(getattr(exc, "response", None), "headers", None)
    if headers is not None:
        for name, scale in (("retry-after-ms", 0.001), ("retry-after", 1.0)):
            parsed = _parse_seconds(headers.get(name))
            if parsed is not None:
                return min(parsed * scale, RETRY_AFTER_MAX_SECONDS)
    match = _RETRY_IN_TEXT.search(text)
    if match is None:
        return None
    unit = (match.group(2) or "s").lower()
    value = float(match.group(1)) * (0.001 if unit == "ms" else 1.0)
    return min(value, RETRY_AFTER_MAX_SECONDS)


def _translate_error(exc: BaseException, secrets: Sequence[str]) -> LLMError:
    raw_status = getattr(exc, "status_code", None)
    status_code = raw_status if isinstance(raw_status, int) else None
    error_type = next(
        (target for source, target in _ERROR_TRANSLATIONS if isinstance(exc, source)),
        _error_type_for_status(status_code),
    )
    detail = f"{type(exc).__name__}: {_scrub(str(exc), secrets)}"
    return _refine_error_type(error_type, status_code, detail)(
        detail=detail,
        status_code=status_code,
        retry_after=_retry_after_seconds(exc, detail),
    )


@contextmanager
def _translate_errors(secrets: Sequence[str]) -> Iterator[None]:
    try:
        yield
    except LLMError:
        raise
    except Exception as exc:
        raise _translate_error(exc, secrets) from None


@contextmanager
def _detached_failures() -> Iterator[None]:
    try:
        yield
    except LLMError as exc:
        exc.__context__ = None
        exc.__cause__ = None
        exc.__suppress_context__ = True
        raise


def _build_kwargs(
    request: CompletionRequest,
    *,
    response_format: type[BaseModel] | None = None,
    stream: bool = False,
) -> dict[str, Any]:
    config = request.config
    kwargs: dict[str, Any] = {
        "model": config.model,
        "messages": [{"role": item.role, "content": item.content} for item in request.messages],
        "timeout": config.timeout_seconds,
        "num_retries": 0,
    }
    api_key = config.api_key.get_secret_value() if config.api_key is not None else ""
    if api_key:
        kwargs["api_key"] = api_key
    if config.api_base:
        kwargs["api_base"] = config.api_base
    temperature = request.temperature if request.temperature is not None else config.temperature
    if temperature is not None:
        kwargs["temperature"] = temperature
    if config.disable_thinking and config.model.startswith("ollama_chat/"):
        kwargs["reasoning_effort"] = "none"
    if request.max_tokens is not None:
        kwargs["max_tokens"] = request.max_tokens
    if response_format is None and request.reply_via == "json_schema":
        response_format = request.reply_schema
    if response_format is not None:
        kwargs["response_format"] = response_format
    elif request.reply_schema is not None:
        kwargs["tools"] = [
            {
                "type": "function",
                "function": {
                    "name": REPLY_TOOL,
                    "description": "Send the reply.",
                    "parameters": request.reply_schema.model_json_schema(),
                },
            }
        ]
        kwargs["tool_choice"] = {"type": "function", "function": {"name": REPLY_TOOL}}
    if stream:
        kwargs["stream"] = True
        kwargs["stream_options"] = {"include_usage": True}
    return kwargs


def _as_count(value: Any) -> int:
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
        return value
    return 0


def _usage(raw: Any) -> Usage:
    if raw is None:
        return Usage()
    prompt = _as_count(getattr(raw, "prompt_tokens", 0))
    completion = _as_count(getattr(raw, "completion_tokens", 0))
    total = _as_count(getattr(raw, "total_tokens", 0)) or prompt + completion
    return Usage(prompt_tokens=prompt, completion_tokens=completion, total_tokens=total)


def _tool_arguments(message: Any) -> str | None:
    """The arguments of the reply tool. Some models answer in plain text instead."""
    for call in getattr(message, "tool_calls", None) or []:
        function = getattr(call, "function", None)
        arguments = getattr(function, "arguments", None)
        if getattr(function, "name", None) == REPLY_TOOL and isinstance(arguments, str):
            return arguments
    return None


def _to_completion(raw: Any, request: CompletionRequest) -> CompletionResponse:
    choices = getattr(raw, "choices", None)
    if not choices:
        raise LLMServiceError("The provider returned an empty response")
    choice = choices[0]
    raw_content = getattr(getattr(choice, "message", None), "content", None)
    content = raw_content if isinstance(raw_content, str) else ""
    if request.reply_schema is not None and request.reply_via == "tool":
        content = _tool_arguments(getattr(choice, "message", None)) or content
    finish_reason = getattr(choice, "finish_reason", None)
    usage = _usage(getattr(raw, "usage", None))
    if usage.total_tokens == 0:
        usage = estimate_usage(request.messages, content)
    return CompletionResponse(
        content=content,
        model=str(getattr(raw, "model", None) or request.config.model),
        finish_reason=str(finish_reason) if finish_reason else None,
        usage=usage,
    )


def _to_stream_chunk(chunk: Any) -> StreamChunk | None:
    choices = getattr(chunk, "choices", None) or []
    delta = ""
    finish_reason: str | None = None
    if choices:
        first = choices[0]
        content = getattr(getattr(first, "delta", None), "content", None)
        delta = content if isinstance(content, str) else ""
        reason = getattr(first, "finish_reason", None)
        finish_reason = str(reason) if reason else None
    raw_usage = getattr(chunk, "usage", None)
    parsed_usage = _usage(raw_usage) if raw_usage is not None else None
    usage = parsed_usage if parsed_usage is not None and parsed_usage.total_tokens > 0 else None
    if not delta and finish_reason is None and usage is None:
        return None
    return StreamChunk(delta=delta, finish_reason=finish_reason, usage=usage)


async def _close_stream(response: Any) -> None:
    closer = getattr(response, "aclose", None)
    if closer is not None:
        await closer()


def _strip_fences(text: str) -> str:
    stripped = text.strip()
    match = _FENCE.match(stripped)
    return match.group(1) if match else stripped


def _slice_object(text: str) -> str | None:
    start = text.find("{")
    end = text.rfind("}")
    if start == -1 or end <= start:
        return None
    return text[start : end + 1]


def _validation_summary(exc: ValidationError) -> str:
    problems = exc.errors(include_url=False, include_context=False, include_input=False)
    parts = [
        f"{'.'.join(str(part) for part in item['loc']) or '<root>'}: {item['msg']}"
        for item in problems
    ]
    return "; ".join(parts)[:MAX_DETAIL_CHARS]


def _parse_structured(content: str, schema: type[T]) -> T:
    text = _strip_fences(content)
    try:
        return schema.model_validate_json(text)
    except ValidationError as first_error:
        candidate = _slice_object(text)
        if candidate is not None and candidate != text:
            try:
                return schema.model_validate_json(candidate)
            except ValidationError:
                pass
        raise LLMStructuredOutputError(
            raw_output=content, detail=_validation_summary(first_error)
        ) from None


def _route_library_logs_through_root() -> None:
    for name in LIBRARY_LOGGER_NAMES:
        library_logger = logging.getLogger(name)
        library_logger.handlers.clear()
        library_logger.propagate = True


class LiteLLMClient:
    def __init__(self) -> None:
        litellm.suppress_debug_info = True
        litellm.disable_token_counter = True
        _route_library_logs_through_root()

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        return await self._complete(request, response_format=None)

    async def complete_structured(
        self, request: CompletionRequest, schema: type[T]
    ) -> StructuredResponse[T]:
        response = await self._complete(request, response_format=schema)
        parsed = _parse_structured(response.content, schema)
        return StructuredResponse[T](parsed=parsed, response=response)

    async def stream(self, request: CompletionRequest) -> AsyncIterator[StreamChunk]:
        secrets = _secrets(request)
        kwargs = _build_kwargs(request, stream=True)
        limit = request.config.timeout_seconds + TIMEOUT_GRACE_SECONDS
        with _detached_failures(), _translate_errors(secrets):
            async with asyncio.timeout(limit):
                response: Any = await litellm.acompletion(**kwargs)
        collected: list[str] = []
        reported_usage = False
        try:
            with _detached_failures(), _translate_errors(secrets):
                chunks = response.__aiter__()
                while True:
                    try:
                        async with asyncio.timeout(limit):
                            chunk = await chunks.__anext__()
                    except StopAsyncIteration:
                        break
                    item = _to_stream_chunk(chunk)
                    if item is None:
                        continue
                    collected.append(item.delta)
                    if item.usage is not None and item.usage.total_tokens > 0:
                        reported_usage = True
                    yield item
            if not reported_usage:
                yield StreamChunk(usage=estimate_usage(request.messages, "".join(collected)))
        finally:
            await _close_stream(response)

    async def _complete(
        self, request: CompletionRequest, *, response_format: type[BaseModel] | None
    ) -> CompletionResponse:
        secrets = _secrets(request)
        kwargs = _build_kwargs(request, response_format=response_format)
        limit = request.config.timeout_seconds + TIMEOUT_GRACE_SECONDS
        with _detached_failures(), _translate_errors(secrets):
            try:
                async with asyncio.timeout(limit):
                    raw: Any = await litellm.acompletion(**kwargs)
            except litellm_errors.BadRequestError as exc:
                # Some models accept only their default temperature.
                if "temperature" not in kwargs or "temperature" not in str(exc).lower():
                    raise
                del kwargs["temperature"]
                async with asyncio.timeout(limit):
                    raw = await litellm.acompletion(**kwargs)
        with _detached_failures():
            return _to_completion(raw, request)
