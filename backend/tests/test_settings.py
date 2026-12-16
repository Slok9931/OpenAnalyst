from app.core.config import Settings


def test_settings_read_environment_values_and_split_cors_origins(monkeypatch) -> None:
    monkeypatch.setenv("APP_NAME", "Test OpenAnalyst")
    monkeypatch.setenv("CORS_ORIGINS", "http://localhost:5173, https://example.test")
    monkeypatch.setenv("MAX_REQUEST_SIZE_MB", "3")

    settings = Settings(_env_file=None)

    assert settings.app_name == "Test OpenAnalyst"
    assert settings.cors_origin_list == ["http://localhost:5173", "https://example.test"]
    assert settings.max_request_size_mb == 3
