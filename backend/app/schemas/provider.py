from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, SecretStr, model_validator

from app.llm.diagnostics import DiagnosisCode
from app.llm.types import Usage
from app.llm.usage import CostEstimate
from app.models import ProviderConfig


class ProviderInfo(BaseModel):
    id: str
    display_name: str
    requires_api_key: bool
    supports_api_base: bool
    requires_api_base: bool
    default_api_base: str | None
    runs_locally: bool


class ProviderRegistryResponse(BaseModel):
    key_storage_mode: Literal["browser", "server"]
    providers: list[ProviderInfo]


class ProviderSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    config_id: UUID | None = None
    provider: str | None = Field(default=None, min_length=1, max_length=64)
    model: str | None = Field(default=None, min_length=1, max_length=255)
    api_key: SecretStr | None = None
    api_base: str | None = Field(default=None, max_length=1024)

    @model_validator(mode="after")
    def require_exactly_one_source(self) -> "ProviderSelection":
        inline = (self.provider, self.model, self.api_key, self.api_base)
        if self.config_id is not None:
            if any(value is not None for value in inline):
                raise ValueError("config_id cannot be combined with inline provider settings")
            return self
        if self.provider is None or self.model is None:
            raise ValueError("Provide either config_id or both provider and model")
        return self


class ProviderConfigCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=128)
    model: str = Field(min_length=1, max_length=255)
    api_key: SecretStr | None = None
    base_url: str | None = Field(default=None, max_length=1024)


class ProviderConfigResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    provider: str
    name: str
    model: str
    base_url: str | None
    has_api_key: bool
    created_at: datetime
    updated_at: datetime

    @classmethod
    def from_record(cls, record: ProviderConfig) -> "ProviderConfigResponse":
        return cls(
            id=record.id,
            provider=record.provider,
            name=record.name,
            model=record.model,
            base_url=record.base_url,
            has_api_key=record.encrypted_api_key is not None,
            created_at=record.created_at,
            updated_at=record.updated_at,
        )


class ProviderConfigListResponse(BaseModel):
    items: list[ProviderConfigResponse]


class ProviderTestError(BaseModel):
    code: DiagnosisCode
    message: str
    status_code: int | None = None
    detail: str | None = None


class ProviderTestResponse(BaseModel):
    ok: bool
    provider: str
    model: str
    latency_ms: int
    usage: Usage | None = None
    cost: CostEstimate | None = None
    error: ProviderTestError | None = None
