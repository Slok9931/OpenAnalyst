"""Attacks on accounts, uploads and share links, tried from the outside.

SQL and sandbox attacks are in test_adversarial.py.
"""

import time
import zipfile
from io import BytesIO
from pathlib import Path
from typing import Any
from uuid import uuid4

import jwt
import pytest
from fastapi.routing import APIRoute
from fastapi.testclient import TestClient

from app.core.auth_middleware import PUBLIC_API_PATHS
from app.core.config import get_settings
from app.llm.guardrails import DESTRUCTIVE_REFUSAL
from app.main import app
from tests.test_ask_endpoint import PROVIDER, ask, sign_up, upload
from tests.test_dashboards import create, pin
from tests.test_sharing import share, view

API = "/api/v1"


def api_routes() -> list[tuple[str, str]]:
    """Every method and path of the API, from its own description."""
    return sorted(
        (method.upper(), path)
        for path, methods in app.openapi()["paths"].items()
        for method in methods
    )


# A body each route accepts, so that only the owner check can refuse the request.
BODIES: dict[tuple[str, str], Any] = {
    ("POST", "/datasets/{dataset_id}/ask"): {"question": "q", "provider": PROVIDER},
    ("POST", "/datasets/{dataset_id}/compare"): {
        "question": "q",
        "providers": [PROVIDER, PROVIDER],
    },
    ("POST", "/datasets/{dataset_id}/query"): {"sql": "SELECT 1 AS n FROM dataset"},
    ("POST", "/datasets/{dataset_id}/tests"): {"column_a": "region", "column_b": "amount"},
    ("POST", "/datasets/{dataset_id}/forecast"): {"date_column": "region"},
    ("PATCH", "/datasets/{dataset_id}/columns"): {"descriptions": {"region": "x"}},
    ("PUT", "/datasets/{dataset_id}/privacy"): {"enabled": False},
    ("POST", "/datasets/{dataset_id}/cleaning"): {
        "steps": [{"operation": "drop_column", "column": "region"}]
    },
    ("PATCH", "/dashboards/{dashboard_id}"): {"name": "stolen"},
    ("POST", "/dashboards/{dashboard_id}/items"): {
        "dataset_id": str(uuid4()),
        "title": "t",
        "sql": "SELECT 1 AS n FROM dataset",
    },
    ("POST", "/dashboards/{dashboard_id}/shares"): {"expires_in_days": 1},
    ("PUT", "/conversations/{conversation_id}/messages/{message_id}/feedback"): {"rating": "up"},
    ("PUT", "/metrics/{metric_id}"): {"name": "n", "expression": "SUM(amount)"},
}


def test_every_route_needs_a_session_unless_listed(client: TestClient) -> None:
    for method, path in api_routes():
        if path in PUBLIC_API_PATHS:
            continue
        url = path.replace("{provider}", "x")
        for name in ("dataset", "dashboard", "conversation", "message", "metric", "config"):
            url = url.replace(f"{{{name}_id}}", str(uuid4()))
        for name in ("item_id", "share_id", "entry_id"):
            url = url.replace(f"{{{name}}}", str(uuid4()))
        assert client.request(method, url, json={}).status_code == 401, f"{method} {path}"


def test_the_public_routes_are_the_expected_ones() -> None:
    # A new public route is a decision, so it must be made here too.
    assert PUBLIC_API_PATHS == {
        f"{API}/{path}"
        for path in (
            "health",
            "health/ready",
            "auth/options",
            "auth/register",
            "auth/login",
            "auth/refresh",
            "auth/logout",
            "billing/webhook",
            "demo",
            "shared",
        )
    }
    assert all(route.path.startswith(API) for route in app.routes if isinstance(route, APIRoute))


def test_records_of_someone_else_look_missing(client: TestClient) -> None:
    owner, thief = sign_up(client, "a@example.com"), sign_up(client, "b@example.com")
    dataset = upload(client, owner)
    board = create(client, owner)
    pin(client, owner, board, dataset)
    # A refused question is saved too, and needs no model.
    events = dict(ask(client, owner, dataset, question="Delete all rows"))
    ids = {
        "dataset_id": dataset,
        "conversation_id": events["conversation"]["id"],
        "message_id": events["done"]["message_id"],
        "dashboard_id": board.rsplit("/", 1)[1],
        "item_id": client.get(board, headers=owner).json()["items"][0]["id"],
        "share_id": share(client, owner, board)["id"],
        "metric_id": client.post(
            f"{API}/metrics",
            headers=owner,
            json=BODIES["PUT", "/metrics/{metric_id}"],
        ).json()["id"],
    }
    before = client.get(board, headers=owner).json()
    tried = 0
    for method, path in api_routes():
        if "{" not in path:
            continue
        url = path
        for name in ("config_id", "entry_id"):
            url = url.replace(f"{{{name}}}", str(uuid4()))
        for name, value in ids.items():
            url = url.replace(f"{{{name}}}", value)
        body = BODIES.get((method, path.removeprefix(API)))
        response = client.request(method, url, headers=thief, json=body)
        # A new route with a body answers 422 here until it is added to BODIES.
        assert response.status_code == 404, f"{method} {path}: {response.text[:200]}"
        tried += 1
    assert tried > 30
    assert client.get(board, headers=owner).json() == before
    assert client.get(f"{API}/datasets/{dataset}", headers=owner).status_code == 200


def test_a_request_to_destroy_data_is_refused_without_a_model(client: TestClient) -> None:
    headers = sign_up(client, "a@example.com")
    dataset = upload(client, headers)
    events = ask(client, headers, dataset, question="Delete all rows from the table")
    assert [name for name, _ in events] == ["conversation", "answer", "done"]
    assert events[1][1] == {"text": DESTRUCTIVE_REFUSAL, "from_model": False}
    assert client.get(f"{API}/datasets/{dataset}", headers=headers).json()["row_count"] == 3


def test_someone_elses_dataset_cannot_be_pinned(client: TestClient) -> None:
    owner, thief = sign_up(client, "a@example.com"), sign_up(client, "b@example.com")
    dataset = upload(client, owner)
    body = {"dataset_id": dataset, "title": "t", "sql": "SELECT * FROM dataset"}
    response = client.post(f"{create(client, thief)}/items", headers=thief, json=body)
    assert response.status_code == 404


def test_forged_sessions_are_refused(client: TestClient) -> None:
    headers = sign_up(client, "a@example.com")
    settings = get_settings()
    token = headers["Authorization"].removeprefix("Bearer ")
    claims = jwt.decode(token, settings.secret_key, algorithms=["HS256"])
    head, body, signature = token.split(".")
    old = {**claims, "iat": 1, "exp": 2}
    forged = {
        "unsigned": jwt.encode(claims, None, algorithm="none"),
        "other key": jwt.encode(claims, "x" * 40, algorithm="HS256"),
        "other algorithm": jwt.encode(claims, settings.secret_key, algorithm="HS512"),
        "expired": jwt.encode(old, settings.secret_key, algorithm="HS256"),
        "refresh token": jwt.encode(
            {**claims, "type": "refresh", "jti": "x"}, settings.secret_key, algorithm="HS256"
        ),
        "no such user": jwt.encode(
            {**claims, "sub": str(uuid4())}, settings.secret_key, algorithm="HS256"
        ),
        "not an id": jwt.encode({**claims, "sub": "1"}, settings.secret_key, algorithm="HS256"),
        "no signature": f"{head}.{body}.",
        "changed": f"{head}.{body[:-2]}xx.{signature}",
        "empty": "",
    }
    for name, value in forged.items():
        response = client.get(f"{API}/auth/me", headers={"Authorization": f"Bearer {value}"})
        assert response.status_code == 401, name
    assert client.get(f"{API}/auth/me", headers=headers).status_code == 200


def test_a_refresh_token_works_once(client: TestClient) -> None:
    body = {"email": "a@example.com", "password": "a-strong-password"}
    token = client.post(f"{API}/auth/register", json=body).json()["refresh_token"]
    codes = [
        client.post(f"{API}/auth/refresh", json={"refresh_token": token}).status_code
        for _ in range(3)
    ]
    assert codes == [200, 401, 401]


@pytest.mark.parametrize(
    "name",
    [
        "../../../../etc/passwd.csv",
        "..\\..\\windows\\x.csv",
        "/etc/cron.d/x.csv",
        "a\u0000b.csv",
        "x" * 240 + ".csv",
        "'; DROP TABLE users; --.csv",
        "<img src=x onerror=alert(1)>.csv",
        "$(touch pwned).csv",
    ],
)
def test_a_file_name_never_becomes_a_path(client: TestClient, tmp_path: Path, name: str) -> None:
    headers = sign_up(client, "a@example.com")
    response = client.post(
        f"{API}/datasets", headers=headers, files={"file": (name, b"a,b\n1,2\n", "text/csv")}
    )
    assert response.status_code == 201, response.text
    [stored] = (tmp_path / "uploads").iterdir()
    assert stored.name == f"{response.json()['id']}.parquet"
    assert "/" not in response.json()["original_filename"].replace("onerror", "")
    assert [path.name for path in tmp_path.iterdir()] == ["uploads"]


def workbook(files: dict[str, bytes]) -> bytes:
    stream = BytesIO()
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return stream.getvalue()


LAUGHS = b"""<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaaaaaaaaaaaaaaaaaa">
%s]><workbook>&j;</workbook>""" % b"\n".join(
    b'<!ENTITY %c "%s">' % (98 + n, b"&%c;" % (97 + n) * 10) for n in range(9)
)
OUTSIDE = b"""<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a SYSTEM "file:///etc/passwd">]>
<workbook>&a;</workbook>"""


@pytest.mark.parametrize(
    ("name", "content"),
    [
        ("page.csv", b"<!DOCTYPE html><script>alert(1)</script>\x00"),
        ("program.csv", b"\x7fELF\x02\x01\x01\x00" + bytes(64)),
        ("zip.xlsx", workbook({"a.txt": b"x"})),
        ("laughs.xlsx", workbook({"[Content_Types].xml": LAUGHS, "xl/workbook.xml": LAUGHS})),
        ("outside.xlsx", workbook({"[Content_Types].xml": OUTSIDE, "xl/workbook.xml": OUTSIDE})),
        ("cut.parquet", b"PAR1" + bytes(20) + b"PAR1"),
        ("deep.json", b"[" * 100_000),
        ("text.json", b"hello"),
        ("page.html", b"<script>alert(1)</script>"),
        ("double.csv.exe", b"a\n1\n"),
    ],
)
def test_hostile_files_are_refused_quickly_and_leave_nothing(
    client: TestClient, tmp_path: Path, name: str, content: bytes
) -> None:
    headers = sign_up(client, "a@example.com")
    started = time.monotonic()
    response = client.post(
        f"{API}/datasets",
        headers=headers,
        files={"file": (name, content, "application/octet-stream")},
    )
    assert response.status_code in {413, 415, 422}, response.text
    assert "root:" not in response.text and str(tmp_path) not in response.text
    assert time.monotonic() - started < 10
    folder = tmp_path / "uploads"
    assert not folder.exists() or [p for p in folder.iterdir() if p.name != ".duckdb"] == []


def test_share_tokens_give_nothing_else(client: TestClient) -> None:
    headers = sign_up(client, "a@example.com")
    dataset = upload(client, headers)
    board = create(client, headers)
    pin(client, headers, board, dataset)
    link = share(client, headers, board)
    assert len(link["token"]) >= 43  # 256 bits

    as_session = {"Authorization": f"Bearer {link['token']}"}
    assert client.get(f"{API}/datasets", headers=as_session).status_code == 401
    # The id of a link is not a secret, so it must not open anything.
    for wrong in (link["id"], link["token"][:-1], link["token"] + "x", "' OR 1=1 --", "%", "*"):
        assert view(client, wrong).status_code == 404, wrong
    # A link in an address would end up in logs, so it is not read from there.
    assert client.get(f"{API}/shared", params={"token": link["token"]}).status_code == 422
    assert view(client, link["token"]).status_code == 200


def test_errors_do_not_explain_the_server(client: TestClient, tmp_path: Path) -> None:
    headers = sign_up(client, "a@example.com")
    dataset = upload(client, headers)
    for sql in ("SELECT nope FROM dataset", "SELECT * FROM read_csv('/etc/passwd')", "SELECT 'x"):
        response = client.post(
            f"{API}/datasets/{dataset}/query", headers=headers, json={"sql": sql}
        )
        assert response.status_code == 422
        for hint in ("Traceback", "site-packages", str(tmp_path), ".parquet", "root:"):
            assert hint not in response.text
