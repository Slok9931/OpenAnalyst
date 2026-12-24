from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api.v1 import sharing
from app.core.database import get_db
from app.main import app
from app.models import ShareLink
from tests.test_ask_endpoint import SQL, sign_up, upload
from tests.test_dashboards import create, pin

SHARED = "/api/v1/shared"


def share(client: TestClient, headers: dict[str, str], url: str, days: int = 7) -> dict[str, str]:
    response = client.post(f"{url}/shares", headers=headers, json={"expires_in_days": days})
    assert response.status_code == 201, response.text
    return response.json()


def view(client: TestClient, token: str):  # type: ignore[no-untyped-def]
    return client.get(SHARED, headers={"X-Share-Token": token})


def test_a_visitor_sees_the_charts_but_not_the_sql_or_ids(client: TestClient) -> None:
    headers = sign_up(client, "a@example.com")
    dataset = upload(client, headers)
    url = create(client, headers)
    pin(client, headers, url, dataset, note="South leads.")
    link = share(client, headers, url)

    response = view(client, link["token"])

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    body = response.json()
    assert body["name"] == "Sales"
    assert body["items"][0]["title"] == "By region"
    assert body["items"][0]["chart"]["kind"] == "bar"
    assert set(body["items"][0]) == {"width", "title", "note", "result", "chart", "refreshed_at"}
    for secret in (SQL, dataset, url.rsplit("/", 1)[1], "a@example.com"):
        assert secret not in response.text


def test_the_token_is_not_stored_or_listed(client: TestClient) -> None:
    headers = sign_up(client, "a@example.com")
    url = create(client, headers)
    link = share(client, headers, url)

    stored = next(app.dependency_overrides[get_db]()).scalar(select(ShareLink))
    listed = client.get(f"{url}/shares", headers=headers)

    assert stored.token_hash != link["token"]
    assert [item["id"] for item in listed.json()["items"]] == [link["id"]]
    assert link["token"] not in listed.text


def test_expired_revoked_wrong_and_missing_tokens_fail(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    headers = sign_up(client, "a@example.com")
    url = create(client, headers)
    expiring, revoked = share(client, headers, url, days=1), share(client, headers, url, days=30)
    assert client.delete(f"{url}/shares/{revoked['id']}", headers=headers).status_code == 204
    assert view(client, expiring["token"]).status_code == 200

    class Later(datetime):
        @classmethod
        def now(cls, tz=None):  # type: ignore[no-untyped-def]
            return datetime.now(UTC) + timedelta(days=1, seconds=1)

    monkeypatch.setattr(sharing, "datetime", Later)
    assert client.get(f"{url}/shares", headers=headers).json()["items"] == []
    for token in (expiring["token"], revoked["token"], "wrong"):
        assert view(client, token).status_code == 404
    assert client.get(SHARED).status_code == 422


def test_links_belong_to_the_owner_and_go_with_the_dashboard(client: TestClient) -> None:
    headers = sign_up(client, "a@example.com")
    other = sign_up(client, "b@example.com")
    url, second = create(client, headers), create(client, headers)
    link = share(client, headers, url)

    assert client.get(f"{url}/shares", headers=other).status_code == 404
    assert client.post(f"{url}/shares", headers=other, json={}).status_code == 404
    assert client.delete(f"{url}/shares/{link['id']}", headers=other).status_code == 404
    assert client.delete(f"{second}/shares/{link['id']}", headers=headers).status_code == 404
    assert client.post(f"{url}/shares", json={}).status_code == 401
    # A link gives read access to one dashboard and nothing else.
    assert client.get(url, headers={"X-Share-Token": link["token"]}).status_code == 401
    for days in (0, 366):
        body = {"expires_in_days": days}
        assert client.post(f"{url}/shares", headers=headers, json=body).status_code == 422

    client.delete(url, headers=headers)
    assert view(client, link["token"]).status_code == 404


def test_the_number_of_links_is_limited(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sharing, "MAX_LINKS", 1)
    headers = sign_up(client, "a@example.com")
    url = create(client, headers)
    share(client, headers, url)
    assert client.post(f"{url}/shares", headers=headers, json={}).status_code == 409
