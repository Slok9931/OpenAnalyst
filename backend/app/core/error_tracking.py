"""Send unexpected errors to Sentry, or a server that speaks its protocol, if SENTRY_DSN is set.

Only the kind of error, its message and where it happened are sent. Never the values of variables,
request bodies, cookies or headers, because those hold people's data and keys.
"""

import logging
from typing import Any

import sentry_sdk
from pydantic import SecretStr
from sentry_sdk.integrations.logging import LoggingIntegration

from app.core.logging_config import sanitize
from app.core.request_log import request_id

_KEPT_REQUEST_FIELDS = ("method",)

# Sentry collects all of this unless told not to, so every kind is named here.
_COLLECT_NOTHING: Any = {
    "user_info": False,
    "cookies": {"mode": "off"},
    "http_headers": {"request": {"mode": "off"}},
    "http_bodies": [],
    "url_query_params": {"mode": "off"},
    "graphql": {"document": False, "variables": False},
    "gen_ai": {"inputs": False, "outputs": False},
    "mcp": {"inputs": False, "outputs": False},
    "database_query_data": False,
    "queues": False,
    "stack_frame_variables": False,
    "frame_context_lines": 0,
}


def _clean(event: Any, _hint: Any) -> Any:
    request = event.get("request") or {}
    event["request"] = {key: request[key] for key in _KEPT_REQUEST_FIELDS if key in request}
    for unwanted in ("user", "breadcrumbs", "server_name", "extra"):
        event.pop(unwanted, None)
    if current := request_id.get():
        event.setdefault("tags", {})["request_id"] = current
    return sanitize(event)


def start_error_tracking(dsn: SecretStr | None, environment: str, **options: Any) -> bool:
    if dsn is None:
        return False
    sentry_sdk.init(
        dsn=dsn.get_secret_value(),
        environment=environment,
        data_collection=_COLLECT_NOTHING,
        max_request_body_size="never",
        max_breadcrumbs=0,
        traces_sample_rate=0,
        auto_session_tracking=False,
        # Only what was logged with a stack trace. Providers that are down are not our errors.
        integrations=[LoggingIntegration(level=None, event_level=logging.ERROR)],
        before_send=_clean,
        **options,
    )
    return True
