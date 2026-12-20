import json
import logging

import pytest

from app.core.logging_config import JsonRedactingFormatter, redact_secrets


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


@pytest.mark.parametrize(
    ("text", "secret"),
    [
        ('{"api_key": "gsk_abcdefghijklmnop123456"}', "gsk_abcdefghijklmnop123456"),
        ("{'api_key': 'gsk_abcdefghijklmnop123456'}", "gsk_abcdefghijklmnop123456"),
        ('{"password": "hunter2hunter2", "user": "a"}', "hunter2hunter2"),
        ('{"secret_key":"abc123def456ghi789"}', "abc123def456ghi789"),
        ("api_key=gsk_abcdefghijklmnop123456", "gsk_abcdefghijklmnop123456"),
    ],
)
def test_redaction_covers_json_and_dict_style_fields(text: str, secret: str) -> None:
    assert secret not in redact_secrets(text)
