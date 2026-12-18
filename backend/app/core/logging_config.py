import json
import logging
import re
import sys
from datetime import UTC, datetime
from typing import Any

_FIELD_VALUE = re.compile(
    r"(?i)(\b(?:api[_-]?key|encryption[_-]?key(?:[_-]?previous)?|access[_-]?token|"
    r"refresh[_-]?token|secret(?:[_-]?key)?|"
    r"password|passwd)\b[\"']?\s*[:=]\s*)(?:\"[^\"]*\"|'[^']*'|[^\s,;&}]+)"
)
_AUTH_HEADER = re.compile(r"(?i)(\bauthorization\b\s*[:=]\s*)(?:bearer\s+)?[^\s,;&}]+")
_BEARER_TOKEN = re.compile(r"(?i)(\bbearer\s+)[A-Za-z0-9._~+/-]+=*")
_PROVIDER_KEY = re.compile(r"\b(?:sk-(?:proj-)?|sk-ant-|AIza)[A-Za-z0-9_-]{12,}\b")
_SENSITIVE_KEYS = {
    "api_key",
    "encryption_key",
    "encryption_key_previous",
    "access_token",
    "refresh_token",
    "authorization",
    "secret",
    "secret_key",
    "password",
    "passwd",
    "credential",
}


def _redact_text(value: str) -> str:
    value = _FIELD_VALUE.sub(r"\1[REDACTED]", value)
    value = _AUTH_HEADER.sub(r"\1[REDACTED]", value)
    value = _BEARER_TOKEN.sub(r"\1[REDACTED]", value)
    return _PROVIDER_KEY.sub("[REDACTED]", value)


def redact_secrets(value: str) -> str:
    return _redact_text(value)


def _sanitize(value: Any, key: str | None = None) -> Any:
    if key is not None and _SENSITIVE_KEYS.__contains__(key.lower().replace("-", "_")):
        return "[REDACTED]"
    if isinstance(value, str):
        return _redact_text(value)
    if isinstance(value, dict):
        return {
            str(item_key): _sanitize(item_value, str(item_key))
            for item_key, item_value in value.items()
        }
    if isinstance(value, (list, tuple)):
        return [_sanitize(item) for item in value]
    if value is None or isinstance(value, (bool, int, float)):
        return value
    return _redact_text(str(value))


class JsonRedactingFormatter(logging.Formatter):
    """Emit one JSON object per record after removing common credential formats."""

    _standard_fields = set(logging.makeLogRecord({}).__dict__) | {"message", "asctime"}

    def format(self, record: logging.LogRecord) -> str:
        try:
            message = record.getMessage()
        except (TypeError, ValueError):
            message = str(record.msg)

        payload: dict[str, Any] = {
            "timestamp": datetime.fromtimestamp(record.created, UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": _redact_text(message),
        }

        for key, value in record.__dict__.items():
            if key not in self._standard_fields and not key.startswith("_"):
                payload[key] = _sanitize(value, key)

        if record.exc_info:
            payload["exception"] = _redact_text(self.formatException(record.exc_info))
        if record.stack_info:
            payload["stack_info"] = _redact_text(self.formatStack(record.stack_info))

        return json.dumps(payload, separators=(",", ":"), default=str)


def configure_logging(level: int = logging.INFO) -> None:
    root_logger = logging.getLogger()
    root_logger.setLevel(level)

    handler = next(
        (item for item in root_logger.handlers if getattr(item, "_openanalyst_json", False)),
        None,
    )
    if handler is None:
        handler = logging.StreamHandler(sys.stdout)
        handler._openanalyst_json = True  # type: ignore[attr-defined]
        root_logger.addHandler(handler)
    handler.setFormatter(JsonRedactingFormatter())
