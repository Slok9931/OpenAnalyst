from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "OpenAnalyst API"
    database_url: str = "sqlite:///./openanalyst.db"
    secret_key: str = "change-me-for-local-development"
    python_analysis_enabled: bool = False
    key_storage_mode: Literal["browser", "server"] = "browser"
    encryption_key: SecretStr | None = None
    llm_max_retries: int = Field(default=2, ge=0, le=10)
    llm_retry_base_delay_seconds: float = Field(default=1.0, ge=0)
    encryption_key_previous: SecretStr | None = None
    sandbox_backend: Literal["docker", "e2b", "local-dev"] = "docker"
    # Turn off on a shared server, where users should not reach your internal network.
    database_connectors_enabled: bool = True
    max_upload_mb: int = Field(default=200, gt=0)
    upload_storage_dir: Path = Path("./storage/uploads")
    max_request_size_mb: int = Field(default=200, gt=0)
    cors_origins: str = "http://localhost:5173"
    rate_limit_requests: int = Field(default=120, gt=0)
    rate_limit_window_seconds: int = Field(default=60, gt=0)
    jwt_algorithm: Literal["HS256"] = "HS256"
    access_token_expire_minutes: int = Field(default=15, gt=0)
    refresh_token_expire_days: int = Field(default=7, gt=0)

    @field_validator("encryption_key", "encryption_key_previous", mode="before")
    @classmethod
    def blank_key_means_unset(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @property
    def previous_encryption_key_list(self) -> list[str]:
        if self.encryption_key_previous is None:
            return []
        raw = self.encryption_key_previous.get_secret_value()
        return [item.strip() for item in raw.split(",") if item.strip()]

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
