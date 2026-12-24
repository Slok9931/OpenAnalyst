"""Remove data that is past its time, once a day: `python -m app.cleanup` runs it now."""

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI

from app.core.config import get_settings
from app.core.database import get_session_factory
from app.data.lifecycle import CleanupReport, clean_up

FIRST_RUN_SECONDS = 5 * 60
INTERVAL_SECONDS = 24 * 3600

logger = logging.getLogger(__name__)


def run_once() -> CleanupReport:
    settings = get_settings()
    with get_session_factory()() as db:
        return clean_up(
            db,
            settings.upload_storage_dir,
            conversation_days=settings.conversation_retention_days,
            usage_days=settings.usage_retention_days,
        )


async def _daily() -> None:
    await asyncio.sleep(FIRST_RUN_SECONDS)
    while True:
        try:
            await asyncio.to_thread(run_once)
        except Exception:
            logger.exception("Cleaning up failed")
        await asyncio.sleep(INTERVAL_SECONDS)


@asynccontextmanager
async def daily_cleanup(_: FastAPI) -> AsyncIterator[None]:
    """Runs next to the server, but only on a real one."""
    if get_settings().environment != "production":
        yield
        return
    task = asyncio.create_task(_daily())
    try:
        yield
    finally:
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task


if __name__ == "__main__":
    print(run_once())
