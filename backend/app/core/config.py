from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        env_parse_delimiter=",",
        extra="ignore",
    )

    app_name: str = "OpenAnalyst API"
    database_url: str = "sqlite:///./openanalyst.db"
    secret_key: str = "change-me-for-local-development"
    key_storage_mode: Literal["browser", "server"] = "browser"
    sandbox_backend: Literal["docker", "e2b", "local-dev"] = "docker"
    max_upload_mb: int = Field(default=200, gt=0)
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:5173"])


@lru_cache
def get_settings() -> Settings:
    return Settings()
