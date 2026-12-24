import logging
import time
import uuid
from typing import Any

from app.core.logging_config import redact_secrets
from app.llm.types import CompletionRequest, CompletionResponse

MAX_TEXT_CHARS = 8000

logger = logging.getLogger(__name__)


class Trace:
    def __init__(self, secrets: tuple[str, ...] = ()) -> None:
        self.request_id = uuid.uuid4().hex
        self._secrets = tuple(secret for secret in secrets if secret)
        self._started = time.perf_counter()
        self._stages: list[tuple[str, float]] = []
        self._calls: list[dict[str, Any]] = []

    def clean(self, text: str) -> str:
        for secret in self._secrets:
            text = text.replace(secret, "[REDACTED]")
        return redact_secrets(text)[:MAX_TEXT_CHARS]

    def stage(self, name: str) -> None:
        self._stages.append((name, time.perf_counter()))

    def call(
        self,
        purpose: str,
        model: str,
        request: CompletionRequest,
        *,
        latency_ms: int,
        response: CompletionResponse | None = None,
        error: str | None = None,
    ) -> None:
        usage = response.usage if response else None
        self._calls.append(
            {
                "purpose": purpose,
                "model": model,
                "messages": [
                    {"role": m.role, "content": self.clean(m.content)} for m in request.messages
                ],
                "reply": self.clean(response.content) if response else None,
                "error": error,
                "latency_ms": latency_ms,
                "prompt_tokens": usage.prompt_tokens if usage else 0,
                "completion_tokens": usage.completion_tokens if usage else 0,
            }
        )

    def export(self) -> dict[str, Any]:
        now = time.perf_counter()
        # A request that is refused at once has no stages.
        ends = [start for _, start in self._stages[1:]] + [now] * bool(self._stages)
        stages = [
            {"stage": name, "duration_ms": round((end - start) * 1000)}
            for (name, start), end in zip(self._stages, ends, strict=True)
        ]
        trace = {
            "request_id": self.request_id,
            "total_ms": round((now - self._started) * 1000),
            "stages": stages,
            "calls": self._calls,
        }
        summary = [
            {key: value for key, value in call.items() if key not in {"messages", "reply"}}
            for call in self._calls
        ]
        logger.info("Request trace", extra={**trace, "calls": summary})
        return trace
