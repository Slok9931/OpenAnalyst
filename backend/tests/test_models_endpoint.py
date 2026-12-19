from collections.abc import Mapping

import pytest
from fastapi.testclient import TestClient

from app.llm import CatalogEntry, get_model_catalog
from app.main import app

LIST_URL = "/api/v1/models"
CAPS_URL = "/api/v1/models/capabilities"

ENTRIES: dict[tuple[str, str], CatalogEntry] = {
    ("openai", "gpt-b"): CatalogEntry(
        context_window=128000,
        max_output_tokens=16384,
        supports_json_schema=True,
        supports_tool_calling=True,
    ),
    ("openai", "gpt-a"): CatalogEntry(supports_json_schema=False),
    ("openrouter", "openai/gpt-4o"): CatalogEntry(context_window=64000),
    ("ollama", "llama3.1"): CatalogEntry(context_window=8192, supports_tool_calling=True),
}


class FakeCatalog:
    def find(self, catalog_provider: str, model: str) -> CatalogEntry | None:
        return ENTRIES.get((catalog_provider, model))

    def chat_models(self, catalog_provider: str) -> Mapping[str, CatalogEntry]:
        return {m: e for (p, m), e in ENTRIES.items() if p == catalog_provider}


@pytest.fixture
def headers(client: TestClient) -> dict[str, str]:
    app.dependency_overrides[get_model_catalog] = FakeCatalog
    response = client.post(
        "/api/v1/auth/register",
        json={"email": "models@example.com", "password": "a-strong-password"},
    )
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_endpoints_require_authentication(client: TestClient) -> None:
    assert client.get(LIST_URL, params={"provider": "openai"}).status_code == 401
    assert client.get(CAPS_URL, params={"provider": "openai", "model": "x"}).status_code == 401


def test_list_returns_sorted_models_with_capabilities(
    client: TestClient, headers: dict[str, str]
) -> None:
    response = client.get(LIST_URL, params={"provider": "openai"}, headers=headers)

    assert response.status_code == 200
    body = response.json()
    assert body["provider"] == "openai"
    assert [item["id"] for item in body["models"]] == ["gpt-a", "gpt-b"]
    assert body["models"][1]["capabilities"] == {
        "supports_json_schema": True,
        "supports_tool_calling": True,
        "supports_streaming": True,
        "context_window": 128000,
        "context_window_is_upper_bound": False,
        "max_output_tokens": 16384,
        "source": "catalog",
    }
    assert body["models"][0]["capabilities"]["supports_json_schema"] is False


def test_provider_names_are_normalised(client: TestClient, headers: dict[str, str]) -> None:
    response = client.get(LIST_URL, params={"provider": "  OpenAI "}, headers=headers)

    assert response.status_code == 200
    assert response.json()["provider"] == "openai"


def test_nested_openrouter_model_ids_are_listed_as_users_type_them(
    client: TestClient, headers: dict[str, str]
) -> None:
    body = client.get(LIST_URL, params={"provider": "openrouter"}, headers=headers).json()

    assert [item["id"] for item in body["models"]] == ["openai/gpt-4o"]


def test_custom_endpoints_have_no_catalog_to_list(
    client: TestClient, headers: dict[str, str]
) -> None:
    body = client.get(LIST_URL, params={"provider": "openai_compatible"}, headers=headers).json()

    assert body["models"] == []


def test_capabilities_lookup_for_a_known_model(client: TestClient, headers: dict[str, str]) -> None:
    response = client.get(
        CAPS_URL, params={"provider": "openai", "model": "gpt-b"}, headers=headers
    )

    assert response.status_code == 200
    body = response.json()
    assert body["provider"] == "openai" and body["model"] == "gpt-b"
    assert body["capabilities"]["context_window"] == 128000
    assert body["capabilities"]["source"] == "catalog"


def test_capabilities_for_an_unknown_model_are_unknown_not_an_error(
    client: TestClient, headers: dict[str, str]
) -> None:
    response = client.get(
        CAPS_URL, params={"provider": "openai", "model": "gpt-from-the-future"}, headers=headers
    )

    assert response.status_code == 200
    caps = response.json()["capabilities"]
    assert caps["source"] == "unknown"
    assert caps["supports_json_schema"] is None
    assert caps["supports_tool_calling"] is None
    assert caps["supports_streaming"] is True


def test_model_names_with_slashes_work_as_query_parameters(
    client: TestClient, headers: dict[str, str]
) -> None:
    response = client.get(
        CAPS_URL, params={"provider": "openrouter", "model": "openai/gpt-4o"}, headers=headers
    )

    assert response.json()["capabilities"]["context_window"] == 64000


def test_local_models_get_defaults_and_an_upper_bound_warning(
    client: TestClient, headers: dict[str, str]
) -> None:
    known = client.get(
        CAPS_URL, params={"provider": "ollama", "model": "llama3.1"}, headers=headers
    ).json()["capabilities"]
    custom = client.get(
        CAPS_URL, params={"provider": "ollama", "model": "my-own-tune"}, headers=headers
    ).json()["capabilities"]

    assert known["context_window"] == 8192 and known["context_window_is_upper_bound"] is True
    assert custom["source"] == "provider_default"
    assert custom["supports_json_schema"] is True
    assert custom["context_window"] is None


@pytest.mark.parametrize(
    ("url", "params"),
    [
        (LIST_URL, {}),
        (LIST_URL, {"provider": ""}),
        (LIST_URL, {"provider": "skynet"}),
        (LIST_URL, {"provider": "x" * 100}),
        (CAPS_URL, {"provider": "openai"}),
        (CAPS_URL, {"model": "gpt-b"}),
        (CAPS_URL, {"provider": "openai", "model": ""}),
        (CAPS_URL, {"provider": "openai", "model": "   "}),
        (CAPS_URL, {"provider": "skynet", "model": "gpt-b"}),
        (CAPS_URL, {"provider": "openai", "model": "m" * 300}),
    ],
)
def test_invalid_queries_are_rejected(
    client: TestClient, headers: dict[str, str], url: str, params: dict[str, str]
) -> None:
    assert client.get(url, params=params, headers=headers).status_code == 422


def test_unknown_provider_error_lists_the_supported_ones(
    client: TestClient, headers: dict[str, str]
) -> None:
    response = client.get(LIST_URL, params={"provider": "skynet"}, headers=headers)

    assert "openai_compatible" in response.json()["error"]["message"]


def test_the_real_catalog_serves_requests_without_overrides(client: TestClient) -> None:
    response = client.post(
        "/api/v1/auth/register", json={"email": "real@example.com", "password": "a-strong-password"}
    )
    auth = {"Authorization": f"Bearer {response.json()['access_token']}"}

    listing = client.get(LIST_URL, params={"provider": "anthropic"}, headers=auth)
    first = listing.json()["models"][0]
    lookup = client.get(
        CAPS_URL, params={"provider": "anthropic", "model": first["id"]}, headers=auth
    )

    assert listing.status_code == 200 and lookup.status_code == 200
    assert lookup.json()["capabilities"] == first["capabilities"]
