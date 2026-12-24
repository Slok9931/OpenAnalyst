import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.core.config import DEFAULT_SECRET_KEY, Settings, get_settings
from app.llm.errors import LLMConfigurationError
from app.llm.providers import build_llm_config, list_providers


def test_settings_read_environment_values_and_split_cors_origins(monkeypatch) -> None:
    monkeypatch.setenv("APP_NAME", "Test OpenAnalyst")
    monkeypatch.setenv("CORS_ORIGINS", "http://localhost:5173, https://example.test")
    monkeypatch.setenv("MAX_REQUEST_SIZE_MB", "3")

    settings = Settings(_env_file=None)

    assert settings.app_name == "Test OpenAnalyst"
    assert settings.cors_origin_list == ["http://localhost:5173", "https://example.test"]
    assert settings.max_request_size_mb == 3


@pytest.mark.parametrize("secret", [DEFAULT_SECRET_KEY, "short"])
def test_production_refuses_a_weak_secret(secret: str) -> None:
    with pytest.raises(ValidationError, match="SECRET_KEY"):
        Settings(_env_file=None, environment="production", secret_key=secret)
    Settings(_env_file=None, environment="production", secret_key="x" * 32)
    Settings(_env_file=None, secret_key=secret)


def test_a_shared_server_can_refuse_addresses_users_choose(monkeypatch) -> None:
    monkeypatch.setattr(get_settings(), "custom_model_addresses_enabled", False)

    assert {"ollama", "openai_compatible"}.isdisjoint(spec.id for spec in list_providers())
    for provider in ("ollama", "openai_compatible"):
        with pytest.raises(LLMConfigurationError, match="turned off"):
            build_llm_config(provider, "m", api_base="http://169.254.169.254")
    assert build_llm_config("groq", "m", api_key="k").api_base is None


def test_registration_can_be_closed(client: TestClient, monkeypatch) -> None:
    account = {"email": "a@example.com", "password": "a-strong-password"}
    assert client.post("/api/v1/auth/register", json=account).status_code == 201
    monkeypatch.setattr(get_settings(), "registration_enabled", False)

    other = {**account, "email": "b@example.com"}
    assert client.post("/api/v1/auth/register", json=other).status_code == 403
    assert client.post("/api/v1/auth/login", json=account).status_code == 200
