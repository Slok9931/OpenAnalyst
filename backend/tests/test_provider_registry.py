from fastapi.testclient import TestClient

from tests.test_dataset_endpoints import register_user


def test_lists_supported_providers_for_signed_in_users(client: TestClient) -> None:
    assert client.get("/api/v1/providers").status_code == 401
    token = register_user(client, "registry@example.com")

    response = client.get("/api/v1/providers", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 200, response.text
    body = response.json()
    assert body["key_storage_mode"] in {"browser", "server"}
    providers = {item["id"]: item for item in body["providers"]}
    assert providers["openai"]["requires_api_key"] is True
    assert providers["ollama"]["default_api_base"] == "http://localhost:11434"
