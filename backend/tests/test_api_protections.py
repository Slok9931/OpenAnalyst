from fastapi.testclient import TestClient

from app.core.config import get_settings
from app.main import create_app


def test_cors_allows_configured_frontend_origin(client: TestClient) -> None:
    response = client.options(
        "/api/v1/auth/me",
        headers={
            "Origin": "http://localhost:5173",
            "Access-Control-Request-Method": "GET",
        },
    )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"


def test_rate_limit_returns_429_after_configured_request_count(monkeypatch) -> None:
    monkeypatch.setenv("RATE_LIMIT_REQUESTS", "1")
    get_settings.cache_clear()
    application = create_app()

    with TestClient(application) as test_client:
        first = test_client.get("/api/v1/health")
        limited = test_client.get("/api/v1/health")

    get_settings.cache_clear()
    assert first.status_code == 200
    assert limited.status_code == 429
    assert limited.json()["error"]["code"] == "rate_limit_exceeded"
    assert "retry-after" in limited.headers


def test_request_body_size_limit_returns_413(monkeypatch) -> None:
    monkeypatch.setenv("MAX_REQUEST_SIZE_MB", "1")
    get_settings.cache_clear()
    application = create_app()

    with TestClient(application) as test_client:
        response = test_client.post(
            "/api/v1/auth/register",
            content=b"x" * (1024 * 1024 + 1),
            headers={"content-type": "application/json"},
        )

    get_settings.cache_clear()
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "request_too_large"
