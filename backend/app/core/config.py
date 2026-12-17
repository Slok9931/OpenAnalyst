from functools import lru_cache
from pathlib import Path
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
    upload_storage_dir: Path = Path("./storage/uploads")
    max_request_size_mb: int = Field(default=200, gt=0)
    cors_origins: str = "http://localhost:5173"
    rate_limit_requests: int = Field(default=120, gt=0)
    rate_limit_window_seconds: int = Field(default=60, gt=0)
    jwt_algorithm: Literal["HS256"] = "HS256"
    access_token_expire_minutes: int = Field(default=15, gt=0)
    refresh_token_expire_days: int = Field(default=7, gt=0)

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
