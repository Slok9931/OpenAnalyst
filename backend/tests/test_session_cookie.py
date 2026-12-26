"""The long-lived half of a session is a cookie that scripts cannot read."""

from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app.api.v1 import auth
from app.core.session_cookie import COOKIE_NAME

API = "/api/v1/auth"
BODY = {"email": "a@example.com", "password": "a-strong-password"}


def cookie_of(response) -> str:
    return response.headers["set-cookie"]


def renew(client: TestClient, token: str, **headers: str) -> int:
    """Renew with this token, whatever the browser holds now."""
    client.cookies.clear()
    cookies = {"Cookie": f"{COOKIE_NAME}={token}"}
    return client.post(f"{API}/refresh", headers=cookies | headers).status_code


def test_the_cookie_is_out_of_reach_for_scripts_and_other_sites(client: TestClient) -> None:
    created = client.post(f"{API}/register", json=BODY)
    signed_in = client.post(f"{API}/login", json=BODY)
    renewed = client.post(f"{API}/refresh")

    for response in (created, signed_in, renewed):
        assert response.status_code < 300 and "refresh_token" not in response.text
        cookie = cookie_of(response)
        for part in ("HttpOnly", "SameSite=strict", "Path=/api/v1/auth", "Max-Age=604800"):
            assert part in cookie
        assert client.cookies[COOKIE_NAME] not in response.text


def test_the_cookie_only_travels_encrypted_where_the_page_does(client: TestClient) -> None:
    plain = client.post(f"{API}/register", json=BODY)
    # Behind a tunnel, only the address of the page says so.
    tunnel = client.post(f"{API}/login", json=BODY, headers={"Origin": "https://testserver"})

    assert "Secure" not in cookie_of(plain)
    assert "Secure" in cookie_of(tunnel)


def test_a_renewed_session_works_and_the_cookie_changes(client: TestClient) -> None:
    client.post(f"{API}/register", json=BODY)
    before = client.cookies[COOKIE_NAME]

    token = client.post(f"{API}/refresh").json()["access_token"]

    assert client.cookies[COOKIE_NAME] != before
    me = client.get(f"{API}/me", headers={"Authorization": f"Bearer {token}"})
    assert me.json()["email"] == BODY["email"]


def test_an_old_cookie_works_again_only_for_a_moment(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    client.post(f"{API}/register", json=BODY)
    first = client.cookies[COOKIE_NAME]

    # A page that is reloaded twice may never see the first answer.
    assert [renew(client, first) for _ in range(2)] == [200, 200]

    monkeypatch.setattr(auth, "REUSE_GRACE", timedelta(0))
    client.post(f"{API}/login", json=BODY)
    second = client.cookies[COOKIE_NAME]
    assert [renew(client, second) for _ in range(3)] == [200, 401, 401]


def test_signing_out_ends_the_session_at_once(client: TestClient) -> None:
    client.post(f"{API}/register", json=BODY)
    token = client.cookies[COOKIE_NAME]
    # Renewed first, so that a moment of grace is running.
    assert renew(client, token) == 200

    client.cookies.clear()
    ended = client.post(f"{API}/logout", headers={"Cookie": f"{COOKIE_NAME}={token}"})

    assert ended.status_code == 204 and 'openanalyst_session=""' in cookie_of(ended)
    assert renew(client, token) == 401
    assert client.post(f"{API}/logout").status_code == 204  # Also without a session.


@pytest.mark.parametrize("token", ["", "nonsense", None])
def test_a_wrong_cookie_is_refused(client: TestClient, token: str | None) -> None:
    access = client.post(f"{API}/register", json=BODY).json()["access_token"]

    assert renew(client, access if token is None else token) == 401


def test_another_site_cannot_use_the_cookie(client: TestClient) -> None:
    client.post(f"{API}/register", json=BODY)
    token = client.cookies[COOKIE_NAME]

    assert renew(client, token, Origin="https://evil.example") == 403
    assert renew(client, token, Origin="null") == 403
    client.cookies.clear()
    ended = client.post(
        f"{API}/logout",
        headers={"Cookie": f"{COOKIE_NAME}={token}", "Origin": "https://evil.example"},
    )
    assert ended.status_code == 403
    assert renew(client, token, Origin="http://testserver") == 200
    # The cookie alone opens nothing else.
    client.cookies.set(COOKIE_NAME, token)
    assert client.get("/api/v1/datasets").status_code == 401


def test_deleting_the_account_removes_the_cookie(client: TestClient) -> None:
    access = client.post(f"{API}/register", json=BODY).json()["access_token"]
    gone = client.post(
        f"{API}/delete-account",
        json={"password": BODY["password"]},
        headers={"Authorization": f"Bearer {access}"},
    )

    assert gone.status_code == 204 and 'openanalyst_session=""' in cookie_of(gone)
    assert COOKIE_NAME not in client.cookies
