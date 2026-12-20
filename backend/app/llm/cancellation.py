import asyncio
from collections.abc import Awaitable, Callable
from typing import TypeVar

from app.llm.errors import LLMCancelledError

R = TypeVar("R")

DEFAULT_POLL_INTERVAL_SECONDS = 0.25


async def run_cancellable(
    awaitable: Awaitable[R],
    is_cancelled: Callable[[], Awaitable[bool]],
    poll_interval: float = DEFAULT_POLL_INTERVAL_SECONDS,
) -> R:
    task = asyncio.ensure_future(awaitable)
    try:
        while True:
            done, _ = await asyncio.wait({task}, timeout=poll_interval)
            if done:
                return task.result()
            if await is_cancelled():
                task.cancel()
                await asyncio.wait({task})
                raise LLMCancelledError()
    finally:
        if not task.done():
            task.cancel()
