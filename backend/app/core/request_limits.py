import json
import threading
import time
from collections import defaultdict, deque

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.errors import error_payload


class RequestTooLarge(BaseException):
    """Internal signal used to stop an oversized request body read."""


class ApiLimitsMiddleware:
    def __init__(
        self,
        app: ASGIApp,
        *,
        max_request_size_bytes: int,
        rate_limit_requests: int,
        rate_limit_window_seconds: int,
    ) -> None:
        self.app = app
        self.max_request_size_bytes = max_request_size_bytes
        self.rate_limit_requests = rate_limit_requests
        self.rate_limit_window_seconds = rate_limit_window_seconds
        self.request_times: dict[str, deque[float]] = defaultdict(deque)
        self.lock = threading.Lock()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        if (
            path.startswith("/api/v1/")
            and scope.get("method") != "OPTIONS"
            and not self._within_rate_limit(scope)
        ):
            await self._respond(
                send,
                429,
                error_payload("rate_limit_exceeded", "Too many requests"),
                [(b"retry-after", str(self.rate_limit_window_seconds).encode())],
            )
            return

        content_length = self._content_length(scope)
        if content_length is not None and content_length > self.max_request_size_bytes:
            await self._respond(
                send, 413, error_payload("request_too_large", "Request body too large")
            )
            return

        bytes_received = 0

        async def limited_receive() -> Message:
            nonlocal bytes_received
            message = await receive()
            if message["type"] == "http.request":
                bytes_received += len(message.get("body", b""))
                if bytes_received > self.max_request_size_bytes:
                    raise RequestTooLarge
            return message

        try:
            await self.app(scope, limited_receive, send)
        except RequestTooLarge:
            await self._respond(
                send, 413, error_payload("request_too_large", "Request body too large")
            )

    def _within_rate_limit(self, scope: Scope) -> bool:
        client = scope.get("client")
        client_ip = str(client[0]) if client else "unknown"
        now = time.monotonic()
        threshold = now - self.rate_limit_window_seconds
        with self.lock:
            requests = self.request_times[client_ip]
            while requests and requests[0] <= threshold:
                requests.popleft()
            if len(requests) >= self.rate_limit_requests:
                return False
            requests.append(now)
            return True

    def _content_length(self, scope: Scope) -> int | None:
        for name, value in scope.get("headers", []):
            if name.lower() == b"content-length":
                try:
                    return int(value)
                except ValueError:
                    return None
        return None

    async def _respond(
        self,
        send: Send,
        status_code: int,
        body: dict[str, object],
        extra_headers: list[tuple[bytes, bytes]] | None = None,
    ) -> None:
        encoded = json.dumps(body).encode("utf-8")
        headers = [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(encoded)).encode()),
        ]
        headers.extend(extra_headers or [])
        await send({"type": "http.response.start", "status": status_code, "headers": headers})
        await send({"type": "http.response.body", "body": encoded})
