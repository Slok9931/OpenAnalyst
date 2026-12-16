from fastapi.testclient import TestClient

from app.main import create_app


def test_http_and_validation_errors_use_consistent_json(client: TestClient) -> None:
    not_found = client.get("/route-that-does-not-exist")
    invalid_body = client.post(
        "/api/v1/auth/register",
        json={"email": "not-an-email", "password": "sensitive-password-value"},
    )

    assert not_found.status_code == 404
    assert set(not_found.json()) == {"error"}
    assert set(not_found.json()["error"]) == {"code", "message", "details"}
    assert not_found.json()["error"]["code"] == "http_error"
    assert invalid_body.status_code == 422
    assert invalid_body.json()["error"]["code"] == "validation_error"
    assert "sensitive-password-value" not in invalid_body.text


def test_unhandled_errors_return_generic_json_without_exception_details(capfd) -> None:
    application = create_app()

    @application.get("/test-unhandled-error")
    def unhandled_error() -> None:
        raise RuntimeError("api_key=very-secret-value")

    with TestClient(application, raise_server_exceptions=False) as test_client:
        response = test_client.get("/test-unhandled-error")

    assert response.status_code == 500
    assert response.json() == {
        "error": {
            "code": "internal_error",
            "message": "An internal error occurred",
            "details": None,
        }
    }
    assert "very-secret-value" not in response.text
    assert "very-secret-value" not in capfd.readouterr().out
