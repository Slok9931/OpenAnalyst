import json
import logging

from app.core.logging_config import JsonRedactingFormatter


def test_structured_logs_redact_credentials_and_auth_headers() -> None:
    exception = RuntimeError("password=exception-secret")
    record = logging.LogRecord(
        name="test",
        level=logging.WARNING,
        pathname=__file__,
        lineno=1,
        msg="Authorization: Bearer bearer-secret api_key=sk-abcdefghijklmnop",
        args=(),
        exc_info=(RuntimeError, exception, None),
    )
    record.password = "password-secret"

    formatted = JsonRedactingFormatter().format(record)
    payload = json.loads(formatted)

    assert "bearer-secret" not in formatted
    assert "sk-abcdefghijklmnop" not in formatted
    assert "password-secret" not in formatted
    assert "exception-secret" not in formatted
    assert payload["password"] == "[REDACTED]"
    assert payload["level"] == "WARNING"
