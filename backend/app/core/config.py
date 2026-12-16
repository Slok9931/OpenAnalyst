from functools import lru_cache
from typing import Literal

from pydantic import Field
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
    key_storage_mode: Literal["browser", "server"] = "browser"
    sandbox_backend: Literal["docker", "e2b", "local-dev"] = "docker"
    max_upload_mb: int = Field(default=200, gt=0)
    cors_origins: str = "http://localhost:5173"

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
