from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_SECRET_KEY = "change-me-for-local-development"
MIN_SECRET_KEY_CHARS = 32


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "OpenAnalyst API"
    database_url: str = "sqlite:///./openanalyst.db"
    environment: Literal["development", "production"] = "development"
    secret_key: str = DEFAULT_SECRET_KEY
    # Turn off to stop strangers from creating accounts. Existing accounts keep working.
    registration_enabled: bool = True
    # Let visitors look around with made-up data, without an account or a key. See docs/demo.md.
    demo_mode: bool = False
    python_analysis_enabled: bool = False
    key_storage_mode: Literal["browser", "server"] = "browser"
    encryption_key: SecretStr | None = None
    llm_max_retries: int = Field(default=2, ge=0, le=10)
    llm_retry_base_delay_seconds: float = Field(default=1.0, ge=0)
    encryption_key_previous: SecretStr | None = None
    sandbox_backend: Literal["docker", "e2b", "local-dev"] = "docker"
    # Turn off on a shared server, where users should not reach your internal network.
    database_connectors_enabled: bool = True
    # Ollama and other addresses users type in. Turn off on a shared server for the same reason.
    custom_model_addresses_enabled: bool = True
    max_upload_mb: int = Field(default=200, gt=0)
    upload_storage_dir: Path = Path("./storage/uploads")
    max_request_size_mb: int = Field(default=200, gt=0)
    # Both keys turn the Free and Pro plans on. Without them nobody is limited.
    razorpay_key_id: str = ""
    razorpay_key_secret: SecretStr | None = None
    razorpay_webhook_secret: SecretStr | None = None
    pro_monthly_inr: int = Field(default=499, gt=0, le=1_000_000)
    pro_yearly_inr: int = Field(default=4999, gt=0, le=1_000_000)
    # Accounts that always have Pro, separated by commas. Emails are not verified, so create the
    # account before you list it here.
    pro_emails: str = ""
    cors_origins: str = "http://localhost:5173"
    rate_limit_requests: int = Field(default=120, gt=0)
    rate_limit_window_seconds: int = Field(default=60, gt=0)
    # For each user. 0 means no limit.
    uploads_per_hour: int = Field(default=60, ge=0)
    queries_per_hour: int = Field(default=600, ge=0)
    sandbox_minutes_per_day: int = Field(default=30, ge=0)
    storage_mb_per_user: int = Field(default=5000, ge=0)
    # Days to keep conversations nobody opened again, and the log of model calls. 0 means forever.
    conversation_retention_days: int = Field(default=0, ge=0)
    usage_retention_days: int = Field(default=400, ge=0)
    # Where to send unexpected errors: Sentry, or a server of your own that speaks its protocol.
    sentry_dsn: SecretStr | None = None
    jwt_algorithm: Literal["HS256"] = "HS256"
    access_token_expire_minutes: int = Field(default=15, gt=0)
    refresh_token_expire_days: int = Field(default=7, gt=0)

    @field_validator(
        "encryption_key",
        "encryption_key_previous",
        "razorpay_key_secret",
        "razorpay_webhook_secret",
        "sentry_dsn",
        mode="before",
    )
    @classmethod
    def blank_key_means_unset(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value

    @model_validator(mode="after")
    def production_needs_its_own_secret(self) -> "Settings":
        """Anyone could sign in as anyone with the published default key."""
        weak = self.secret_key == DEFAULT_SECRET_KEY or len(self.secret_key) < MIN_SECRET_KEY_CHARS
        if self.environment == "production" and weak:
            raise ValueError(
                f"Set SECRET_KEY to a random value of at least {MIN_SECRET_KEY_CHARS} characters"
            )
        return self

    @model_validator(mode="after")
    def razorpay_needs_both_keys(self) -> "Settings":
        """Half a setup would quietly give everyone Pro for free."""
        if bool(self.razorpay_key_id) != (self.razorpay_key_secret is not None):
            raise ValueError("Set both RAZORPAY_KEY_ID and RAZORPAY_KEY_SECRET, or neither")
        return self

    @model_validator(mode="after")
    def demo_keeps_no_keys(self) -> "Settings":
        """A visitor may try their own key, which must not stay on the server."""
        if self.demo_mode and self.key_storage_mode == "server":
            raise ValueError("DEMO_MODE needs KEY_STORAGE_MODE=browser")
        return self

    @property
    def billing_enabled(self) -> bool:
        return bool(self.razorpay_key_id) and self.razorpay_key_secret is not None

    @property
    def pro_email_list(self) -> list[str]:
        return [email.strip().lower() for email in self.pro_emails.split(",") if email.strip()]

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
