import io
import json
import logging
from collections.abc import Iterator
from typing import Any

import pytest
import sentry_sdk
from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sentry_sdk.transport import Transport
from sqlalchemy.exc import OperationalError

from app.api.v1 import health
from app.core.database import get_db
from app.core.error_tracking import _COLLECT_NOTHING, start_error_tracking
from app.core.errors import install_error_handlers
from app.core.logging_config import JsonRedactingFormatter, configure_logging
from app.core.request_log import RequestLogMiddleware
from app.main import app
from tests.test_ask_endpoint import sign_up

KEY = "gsk_monitoringTestKey1234567890"


@pytest.fixture
def lines() -> Iterator[Any]:
    """The log as it would be printed."""
    stream = io.StringIO()
    handler = logging.StreamHandler(stream)
    handler.setFormatter(JsonRedactingFormatter())
    logging.getLogger().addHandler(handler)
    yield lambda: [json.loads(line) for line in stream.getvalue().splitlines()]
    logging.getLogger().removeHandler(handler)


def test_each_request_is_logged_with_its_id_but_not_its_query(
    client: TestClient, lines: Any
) -> None:
    response = client.get("/api/v1/datasets?search=my-private-words")
    client.get("/api/v1/health")
    [line] = [item for item in lines() if item["message"] == "Request"]
    assert (line["method"], line["path"], line["status"]) == ("GET", "/api/v1/datasets", 401)
    assert line["request_id"] == response.headers["X-Request-ID"]
    assert "my-private-words" not in json.dumps(lines())


@pytest.mark.parametrize(("sent", "kept"), [("abcdef-123456", True), ('x","level":"y', False)])
def test_an_id_from_outside_is_used_only_if_it_is_plain(
    client: TestClient, sent: str, kept: bool
) -> None:
    response = client.get("/api/v1/health", headers={"X-Request-ID": sent})
    assert (response.headers["X-Request-ID"] == sent) is kept


def test_the_web_servers_own_lines_are_redacted_too() -> None:
    logger = logging.getLogger("uvicorn.error")
    logger.addHandler(logging.StreamHandler())
    configure_logging()
    assert logger.handlers == []
    assert logging.getLogger("uvicorn.access").disabled


def test_readiness_needs_the_database_and_room_on_the_disk(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    ready = "/api/v1/health/ready"
    assert client.get(ready).json() == {"status": "ready"}

    with monkeypatch.context() as patch:
        patch.setattr(health, "MIN_FREE_BYTES", 10**18)
        assert client.get(ready).status_code == 503

    class Broken:
        def execute(self, _: object) -> None:
            raise OperationalError("SELECT 1", {}, Exception("password=hunter2"))

    monkeypatch.setitem(app.dependency_overrides, get_db, lambda: Broken())
    response = client.get(ready)
    assert response.status_code == 503
    assert "hunter2" not in response.text


def test_a_crashed_page_can_be_reported(client: TestClient, lines: Any) -> None:
    body = {"message": f"boom {KEY}", "stack": "at x.js:1", "path": "/usage"}
    assert client.post("/api/v1/client-errors", json=body).status_code == 401
    headers = sign_up(client, "a@example.com")
    assert client.post("/api/v1/client-errors", json=body, headers=headers).status_code == 204
    [line] = [item for item in lines() if item["message"] == "A page crashed"]
    assert line["client_message"] == "boom [REDACTED]"
    too_long = {**body, "stack": "x" * 9000}
    assert client.post("/api/v1/client-errors", json=too_long, headers=headers).status_code == 422


class Captured(Transport):
    def __init__(self, options: Any = None) -> None:
        super().__init__(options)
        self.sent: list[bytes] = []

    def capture_envelope(self, envelope: Any) -> None:
        self.sent.append(envelope.serialize())


def test_reported_errors_hold_no_data_of_people() -> None:
    assert start_error_tracking(None, "production") is False
    transport = Captured()
    dsn = SecretStr("https://public@errors.example.com/1")
    broken = FastAPI()
    install_error_handlers(broken)
    broken.add_middleware(RequestLogMiddleware)

    @broken.post("/fail/{name}")
    def fail(name: str) -> None:
        secret_row = "Asha Rao, 9000090000"  # noqa: F841 (a local that must not be sent)
        raise RuntimeError(f"api_key={KEY}")

    try:
        assert start_error_tracking(dsn, "production", transport=transport)
        collected = sentry_sdk.get_client().options["data_collection"]
        logging.getLogger("app.test").warning("a warning about Asha")
        client = TestClient(broken, raise_server_exceptions=False)
        response = client.post(
            "/fail/report?email=asha@example.com",
            json={"question": "salary of Asha"},
            headers={"Authorization": "Bearer abc.def.ghi", "Cookie": "session=1"},
        )
        sentry_sdk.flush()
    finally:
        sentry_sdk.get_client().close()
        sentry_sdk.init()  # Off again for the other tests.
    assert response.status_code == 500
    sent = b"".join(transport.sent).decode()
    assert "RuntimeError" in sent and response.headers["X-Request-ID"] in sent
    for private in (KEY, "Asha", "asha@", "abc.def", "session=1", "9000090000"):
        assert private not in sent
    assert '"vars"' not in sent and '"context_line"' not in sent
    # A kind of data that a later version adds has to be turned off by name.
    assert collected == _COLLECT_NOTHING
