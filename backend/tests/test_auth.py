from fastapi.testclient import TestClient


def register(client: TestClient, email: str = "analyst@example.com") -> dict[str, str]:
    response = client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "a-strong-password"},
    )
    assert response.status_code == 201
    return response.json()


def test_register_returns_token_pair(client: TestClient) -> None:
    tokens = register(client)

    assert tokens["access_token"]
    assert tokens["refresh_token"]
    assert tokens["token_type"] == "bearer"
    assert tokens["expires_in"] > 0


def test_register_rejects_duplicate_email_case_insensitively(client: TestClient) -> None:
    register(client)

    response = client.post(
        "/api/v1/auth/register",
        json={"email": "ANALYST@example.com", "password": "a-strong-password"},
    )

    assert response.status_code == 409


def test_register_rejects_invalid_email_and_short_password(client: TestClient) -> None:
    invalid_email = client.post(
        "/api/v1/auth/register",
        json={"email": "not-an-email", "password": "a-strong-password"},
    )
    short_password = client.post(
        "/api/v1/auth/register",
        json={"email": "analyst@example.com", "password": "short"},
    )

    assert invalid_email.status_code == 422
    assert short_password.status_code == 422


def test_login_accepts_valid_credentials_and_rejects_invalid_credentials(
    client: TestClient,
) -> None:
    register(client)
    valid = client.post(
        "/api/v1/auth/login",
        json={"email": "analyst@example.com", "password": "a-strong-password"},
    )
    invalid = client.post(
        "/api/v1/auth/login",
        json={"email": "analyst@example.com", "password": "incorrect-password"},
    )

    assert valid.status_code == 200
    assert valid.json()["access_token"]
    assert invalid.status_code == 401
    assert invalid.json()["error"]["message"] == "Invalid email or password"


def test_refresh_rotates_token_and_rejects_previous_token(client: TestClient) -> None:
    tokens = register(client)
    refreshed = client.post("/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    replay = client.post("/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]})

    assert refreshed.status_code == 200
    assert refreshed.json()["refresh_token"] != tokens["refresh_token"]
    assert replay.status_code == 401


def test_refresh_rejects_access_token(client: TestClient) -> None:
    tokens = register(client)

    response = client.post("/api/v1/auth/refresh", json={"refresh_token": tokens["access_token"]})

    assert response.status_code == 401


def test_logout_revokes_refresh_token(client: TestClient) -> None:
    tokens = register(client)
    logout = client.post("/api/v1/auth/logout", json={"refresh_token": tokens["refresh_token"]})
    refresh = client.post("/api/v1/auth/refresh", json={"refresh_token": tokens["refresh_token"]})

    assert logout.status_code == 204
    assert refresh.status_code == 401


def test_me_requires_access_token(client: TestClient) -> None:
    missing = client.get("/api/v1/auth/me")
    invalid = client.get("/api/v1/auth/me", headers={"Authorization": "Bearer invalid"})

    assert missing.status_code == 401
    assert invalid.status_code == 401
    assert missing.json()["error"]["code"] == "unauthorized"
    assert set(missing.json()["error"]) == {"code", "message", "details"}


def test_me_returns_authenticated_user(client: TestClient) -> None:
    tokens = register(client)

    response = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {tokens['access_token']}"},
    )

    assert response.status_code == 200
    assert response.json()["email"] == "analyst@example.com"
    assert "password_hash" not in response.json()


def test_me_rejects_refresh_token(client: TestClient) -> None:
    tokens = register(client)

    response = client.get(
        "/api/v1/auth/me",
        headers={"Authorization": f"Bearer {tokens['refresh_token']}"},
    )

    assert response.status_code == 401


def test_me_declares_bearer_authentication_in_openapi(client: TestClient) -> None:
    schema = client.get("/openapi.json").json()

    assert schema["paths"]["/api/v1/auth/me"]["get"]["security"] == [{"HTTPBearer": []}]
    assert "HTTPBearer" in schema["components"]["securitySchemes"]


def test_a_password_can_be_reset_from_the_terminal(client: TestClient) -> None:
    from app.core.database import get_db
    from app.main import app
    from app.reset_password import reset

    account = {"email": "forgot@example.com", "password": "the-old-password"}
    client.post("/api/v1/auth/register", json=account)
    db = next(app.dependency_overrides[get_db]())
    assert reset(db, "nobody@example.com", "a-new-password") == "No account has this email"
    assert "at least 8" in (reset(db, "forgot@example.com", "short") or "")
    assert reset(db, " Forgot@Example.com ", "a-new-password") is None
    db.close()
    assert client.post("/api/v1/auth/login", json=account).status_code == 401
    account["password"] = "a-new-password"
    assert client.post("/api/v1/auth/login", json=account).status_code == 200
