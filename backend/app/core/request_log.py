"""One log line for each request, with an id that every other line of that request carries too."""

import logging
import re
import time
from contextvars import ContextVar
from uuid import uuid4

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.errors import unexpected_error

request_id: ContextVar[str | None] = ContextVar("request_id", default=None)

logger = logging.getLogger(__name__)

_QUIET = {"/api/v1/health", "/api/v1/health/ready"}
_ID = re.compile(r"[A-Za-z0-9_-]{8,64}")


class RequestLogMiddleware:
    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        # An id from a proxy in front is kept, if it cannot forge a log line.
        sent = dict(scope["headers"]).get(b"x-request-id", b"").decode("latin-1")
        current = sent if _ID.fullmatch(sent) else uuid4().hex
        token = request_id.set(current)
        started = time.monotonic()
        status = 500
        started_answer = False

        async def send_with_id(message: Message) -> None:
            nonlocal status, started_answer
            if message["type"] == "http.response.start":
                status, started_answer = message["status"], True
                message["headers"] = [*message["headers"], (b"x-request-id", current.encode())]
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        except Exception as error:
            # Here rather than in a handler of the app, which would run outside this middleware
            # and so answer and log without the id.
            answer = unexpected_error(error)
            if started_answer:
                raise
            await answer(scope, receive, send_with_id)
        finally:
            if scope["path"] not in _QUIET:
                # Without the query, which can hold what someone searched for.
                logger.info(
                    "Request",
                    extra={
                        "method": scope["method"],
                        "path": scope["path"][:300],
                        "status": status,
                        "duration_ms": round((time.monotonic() - started) * 1000),
                    },
                )
            request_id.reset(token)
