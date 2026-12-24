from collections.abc import Callable
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.api.v1 import connectors
from app.connectors.errors import ConnectorError, SourceTooLargeError
from app.connectors.sheets import download_sheet, export_url
from tests.test_ask_endpoint import CSV, sign_up

KEY = "1AbCdEfGhIjKlMnOpQrStUvWxYz_-0123456789"
LINK = f"https://docs.google.com/spreadsheets/d/{KEY}/edit?gid=5#gid=42"
DOWNLOAD = "https://doc-0s-sheets.googleusercontent.com/export/x"
Handler = Callable[[httpx.Request], httpx.Response]


def csv_reply(content: bytes = CSV) -> httpx.Response:
    headers = {
        "content-type": "text/csv",
        "content-disposition": "attachment; filename=\"x.csv\"; filename*=UTF-8''Sales%20-%20Q1.csv",
    }
    return httpx.Response(200, headers=headers, content=content)


def fetch(handler: Handler, folder: Path, limit: int = 1000) -> tuple[int, str | None]:
    return download_sheet(LINK, folder / "s.csv", limit, httpx.MockTransport(handler))


@pytest.mark.parametrize(
    ("link", "expected"),
    [
        (LINK, f"/d/{KEY}/export?format=csv&gid=42"),
        (f" https://docs.google.com/spreadsheets/d/{KEY} ", f"/d/{KEY}/export?format=csv&gid=0"),
        (
            f"https://docs.google.com/spreadsheets/u/1/d/{KEY}/edit?gid=x&y=1#gid=evil",
            f"/d/{KEY}/export?format=csv&gid=0",
        ),
        (
            f"https://docs.google.com/spreadsheets/d/e/{KEY}/pubhtml?gid=7",
            f"/d/e/{KEY}/pub?output=csv&single=true&gid=7",
        ),
    ],
)
def test_finds_the_csv_address(link: str, expected: str) -> None:
    assert export_url(link) == f"https://docs.google.com/spreadsheets{expected}"


@pytest.mark.parametrize(
    "link",
    [
        "not a link",
        f"http://docs.google.com/spreadsheets/d/{KEY}/edit",
        f"https://docs.google.com.evil.example/spreadsheets/d/{KEY}/edit",
        f"https://user@evil.example/spreadsheets/d/{KEY}/edit",
        f"https://docs.google.com@evil.example/spreadsheets/d/{KEY}/edit",
        f"https://docs.google.com/document/d/{KEY}/edit",
        "http://169.254.169.254/latest/meta-data",
    ],
)
def test_refuses_other_links(link: str) -> None:
    with pytest.raises(ConnectorError, match="full link"):
        export_url(link)


def test_follows_google_to_the_file(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "docs.google.com":
            return httpx.Response(307, headers={"location": DOWNLOAD})
        assert str(request.url) == DOWNLOAD
        return csv_reply()

    assert fetch(handler, tmp_path) == (len(CSV), "Sales - Q1")
    assert (tmp_path / "s.csv").read_bytes() == CSV


@pytest.mark.parametrize(
    "place",
    ["https://accounts.google.com/ServiceLogin", "http://localhost:8000/", "//evil.example/x"],
)
def test_never_leaves_google(place: str, tmp_path: Path) -> None:
    asked = []

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append(request.url.host)
        return httpx.Response(302, headers={"location": place})

    with pytest.raises(ConnectorError, match="Anyone with the link"):
        fetch(handler, tmp_path)
    assert asked == ["docs.google.com"]


@pytest.mark.parametrize(
    ("reply", "message"),
    [
        (httpx.Response(401), "Anyone with the link"),
        (httpx.Response(404), "cannot find"),
        (httpx.Response(500), "Try again"),
        (httpx.Response(200, headers={"content-type": "text/html"}), "Anyone with the link"),
        (csv_reply(b""), "empty"),
        (httpx.Response(302, headers={"location": LINK}), "Anyone with the link"),
    ],
)
def test_explains_failures(reply: httpx.Response, message: str, tmp_path: Path) -> None:
    with pytest.raises(ConnectorError, match=message):
        fetch(lambda _: reply, tmp_path)


def test_stops_at_the_size_limit(tmp_path: Path) -> None:
    with pytest.raises(SourceTooLargeError):
        fetch(lambda _: csv_reply(), tmp_path, limit=10)


def test_imports_over_the_api(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    transport = httpx.MockTransport(lambda _: csv_reply())
    monkeypatch.setattr(
        connectors,
        "download_sheet",
        lambda url, file, limit: download_sheet(url, file, limit, transport),
    )
    url = "/api/v1/connectors/google-sheets/import"
    headers = sign_up(client, "a@example.com")

    created = client.post(url, headers=headers, json={"url": LINK})

    assert created.status_code == 201, created.text
    assert created.json()["name"] == "Sales - Q1" and created.json()["row_count"] == 3
    assert client.post(url, headers=headers, json={"url": "nope"}).status_code == 422
    assert client.post(url, json={"url": LINK}).status_code == 401
