import json
import threading
import time
from collections import deque
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any

CHAT_PATH = "/v1/chat/completions"


@dataclass
class Reply:
    status: int = 200
    content: str = "ok"
    tool_arguments: str | None = None
    headers: dict[str, str] = field(default_factory=dict)
    error_body: dict[str, Any] | None = None
    delay: float = 0.0
    stream_pieces: list[str] | None = None
    stream_delay: float = 0.0
    stall_after: int | None = None
    drop_after: int | None = None
    usage: dict[str, int] | None = field(
        default_factory=lambda: {"prompt_tokens": 7, "completion_tokens": 4, "total_tokens": 11}
    )

    @classmethod
    def error(cls, status: int, message: str, code: str | None = None, **headers: str) -> "Reply":
        body = {"error": {"message": message, "type": "error", "code": code}}
        return cls(status=status, error_body=body, headers=dict(headers))


@dataclass
class RecordedRequest:
    path: str
    headers: dict[str, str]
    body: dict[str, Any]


class FakeOpenAIServer:
    def __init__(self) -> None:
        self.requests: list[RecordedRequest] = []
        self.client_disconnected = threading.Event()
        self.default = Reply()
        self.expected_key: str | None = None
        self.known_models: set[str] | None = None
        self._queue: deque[Reply] = deque()
        self._lock = threading.Lock()
        owner = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                return

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                body = json.loads(self.rfile.read(length) or b"{}")
                owner._handle(self, body)

        self._server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._server.daemon_threads = True
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self._server.server_port}/v1"

    def start(self) -> "FakeOpenAIServer":
        self._thread.start()
        return self

    def stop(self) -> None:
        self._server.shutdown()
        self._server.server_close()

    def enqueue(self, *replies: Reply) -> None:
        with self._lock:
            self._queue.extend(replies)

    def _guard(self, handler: BaseHTTPRequestHandler, body: dict[str, Any]) -> Reply | None:
        supplied = handler.headers.get("Authorization", "").removeprefix("Bearer ")
        if self.expected_key is not None and supplied != self.expected_key:
            return Reply.error(401, "Incorrect API key provided", "invalid_api_key")
        model = str(body.get("model", ""))
        if self.known_models is not None and model not in self.known_models:
            return Reply.error(404, f"The model `{model}` does not exist", "model_not_found")
        return None

    def _next_reply(self) -> Reply:
        with self._lock:
            return self._queue.popleft() if self._queue else self.default

    def _handle(self, handler: BaseHTTPRequestHandler, body: dict[str, Any]) -> None:
        with self._lock:
            self.requests.append(
                RecordedRequest(
                    handler.path, {k.lower(): v for k, v in handler.headers.items()}, body
                )
            )
        reply = self._guard(handler, body) or self._next_reply()
        if reply.delay:
            time.sleep(reply.delay)
        try:
            if reply.error_body is not None or reply.status != 200:
                self._send_json(handler, reply.status, reply.error_body or {}, reply.headers)
            elif body.get("stream"):
                self._send_stream(handler, body, reply)
            else:
                self._send_json(handler, 200, self._completion(body, reply), reply.headers)
        except (BrokenPipeError, ConnectionResetError):
            self.client_disconnected.set()

    def _completion(self, body: dict[str, Any], reply: Reply) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "id": "chatcmpl-1",
            "object": "chat.completion",
            "model": body.get("model", "m"),
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": reply.content},
                    "finish_reason": "stop",
                }
            ],
        }
        if reply.tool_arguments is not None:
            function = {
                "name": body["tools"][0]["function"]["name"],
                "arguments": reply.tool_arguments,
            }
            payload["choices"][0]["message"] = {
                "role": "assistant",
                "content": None,
                "tool_calls": [{"id": "call_1", "type": "function", "function": function}],
            }
        if reply.usage is not None:
            payload["usage"] = reply.usage
        return payload

    def _send_json(
        self,
        handler: BaseHTTPRequestHandler,
        status: int,
        payload: dict[str, Any],
        headers: dict[str, str],
    ) -> None:
        data = json.dumps(payload).encode()
        handler.send_response(status)
        handler.send_header("Content-Type", "application/json")
        handler.send_header("Content-Length", str(len(data)))
        for name, value in headers.items():
            handler.send_header(name.replace("_", "-"), value)
        handler.end_headers()
        handler.wfile.write(data)

    def _send_stream(
        self, handler: BaseHTTPRequestHandler, body: dict[str, Any], reply: Reply
    ) -> None:
        handler.send_response(200)
        handler.send_header("Content-Type", "text/event-stream")
        handler.end_headers()
        model = body.get("model", "m")
        pieces = reply.stream_pieces if reply.stream_pieces is not None else list(reply.content)
        for index, piece in enumerate(pieces):
            if reply.drop_after is not None and index >= reply.drop_after:
                handler.connection.close()
                return
            if reply.stall_after is not None and index >= reply.stall_after:
                time.sleep(30)
            self._sse(handler, model, {"content": piece}, None)
            if reply.stream_delay:
                time.sleep(reply.stream_delay)
        self._sse(handler, model, {}, "stop")
        if reply.usage is not None:
            frame = {
                "id": "chatcmpl-1",
                "object": "chat.completion.chunk",
                "model": model,
                "choices": [],
                "usage": reply.usage,
            }
            handler.wfile.write(b"data: " + json.dumps(frame).encode() + b"\n\n")
        handler.wfile.write(b"data: [DONE]\n\n")
        handler.wfile.flush()

    def _sse(
        self,
        handler: BaseHTTPRequestHandler,
        model: str,
        delta: dict[str, Any],
        finish: str | None,
    ) -> None:
        frame = {
            "id": "chatcmpl-1",
            "object": "chat.completion.chunk",
            "model": model,
            "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
        }
        handler.wfile.write(b"data: " + json.dumps(frame).encode() + b"\n\n")
        handler.wfile.flush()
