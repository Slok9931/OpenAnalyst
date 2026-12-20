import asyncio
import logging
import random
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from typing import TypeVar

from pydantic import BaseModel, ConfigDict, Field

from app.llm.client import LLMClient
from app.llm.errors import (
    LLMConnectionError,
    LLMError,
    LLMRateLimitError,
    LLMServiceError,
    LLMTimeoutError,
)
from app.llm.types import CompletionRequest, CompletionResponse, StreamChunk, StructuredResponse

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)
R = TypeVar("R")

RETRYABLE_ERRORS = (LLMRateLimitError, LLMServiceError, LLMConnectionError)


class RetryPolicy(BaseModel):
    model_config = ConfigDict(frozen=True)

    max_retries: int = Field(default=2, ge=0, le=10)
    base_delay_seconds: float = Field(default=1.0, ge=0)
    multiplier: float = Field(default=2.0, ge=1)
    max_delay_seconds: float = Field(default=20.0, gt=0)
    max_total_seconds: float | None = Field(default=120.0, gt=0)
    retry_timeouts: bool = False


class RetryingLLMClient:
    def __init__(
        self,
        inner: LLMClient,
        policy: RetryPolicy | None = None,
        *,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        clock: Callable[[], float] = time.monotonic,
        rng: random.Random | None = None,
    ) -> None:
        self._inner = inner
        self._policy = policy or RetryPolicy()
        self._sleep = sleep
        self._clock = clock
        self._rng = rng or random.Random()

    @property
    def inner(self) -> LLMClient:
        return self._inner

    @property
    def policy(self) -> RetryPolicy:
        return self._policy

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        return await self._run(request, lambda: self._inner.complete(request))

    async def complete_structured(
        self, request: CompletionRequest, schema: type[T]
    ) -> StructuredResponse[T]:
        return await self._run(request, lambda: self._inner.complete_structured(request, schema))

    async def stream(self, request: CompletionRequest) -> AsyncIterator[StreamChunk]:
        started_at = self._clock()
        attempt = 0
        while True:
            iterator = self._inner.stream(request)
            delivered = False
            try:
                async for chunk in iterator:
                    delivered = True
                    yield chunk
                return
            except LLMError as exc:
                delay = None if delivered else self._next_delay(exc, request, attempt, started_at)
                if delay is None:
                    raise
                await self._wait(exc, attempt, delay)
                attempt += 1
            finally:
                closer = getattr(iterator, "aclose", None)
                if closer is not None:
                    await closer()

    async def _run(self, request: CompletionRequest, call: Callable[[], Awaitable[R]]) -> R:
        started_at = self._clock()
        attempt = 0
        while True:
            try:
                return await call()
            except LLMError as exc:
                delay = self._next_delay(exc, request, attempt, started_at)
                if delay is None:
                    raise
                await self._wait(exc, attempt, delay)
                attempt += 1

    async def _wait(self, error: LLMError, attempt: int, delay: float) -> None:
        logger.warning(
            "LLM request will be retried",
            extra={
                "attempt": attempt + 1,
                "delay_seconds": round(delay, 3),
                "error_type": type(error).__name__,
                "status_code": error.status_code,
            },
        )
        await self._sleep(delay)

    def _next_delay(
        self, error: LLMError, request: CompletionRequest, attempt: int, started_at: float
    ) -> float | None:
        policy = self._policy
        retries = request.max_retries if request.max_retries is not None else policy.max_retries
        if attempt >= retries or not self._is_retryable(error):
            return None
        ceiling = min(
            policy.max_delay_seconds, policy.base_delay_seconds * policy.multiplier**attempt
        )
        delay = ceiling / 2 + self._rng.random() * ceiling / 2
        if error.retry_after is not None:
            if error.retry_after > policy.max_delay_seconds:
                return None
            delay = max(delay, error.retry_after)
        budget = policy.max_total_seconds
        if budget is not None and self._clock() - started_at + delay > budget:
            return None
        return delay

    def _is_retryable(self, error: LLMError) -> bool:
        if isinstance(error, RETRYABLE_ERRORS):
            return True
        return self._policy.retry_timeouts and isinstance(error, LLMTimeoutError)
