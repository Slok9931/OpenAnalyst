import logging
import time
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.v1.auth import get_current_user
from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.encryption import EncryptionConfigurationError, EnvelopeEncryptor, build_encryptor
from app.llm.call_log import record_llm_call
from app.llm.cancellation import run_cancellable
from app.llm.capabilities import ModelCatalog
from app.llm.client import LLMClient
from app.llm.diagnostics import diagnose
from app.llm.errors import (
    LLMCancelledError,
    LLMConfigurationError,
    LLMConfigurationNotFoundError,
    LLMError,
)
from app.llm.factory import get_llm_client, get_model_catalog
from app.llm.key_store import (
    create_provider_config,
    delete_provider_config,
    list_provider_configs,
)
from app.llm.ollama import OllamaStatus, check_ollama
from app.llm.providers import build_llm_config, list_providers
from app.llm.resolver import resolve_llm_target
from app.llm.types import CompletionRequest, Message
from app.llm.usage import estimate_cost
from app.models import User
from app.schemas.provider import (
    ProviderConfigCreate,
    ProviderConfigListResponse,
    ProviderConfigResponse,
    ProviderInfo,
    ProviderRegistryResponse,
    ProviderSelection,
    ProviderTestError,
    ProviderTestResponse,
)

logger = logging.getLogger(__name__)

TEST_PROMPT = "Reply with the single word: ok"
TEST_MAX_TOKENS = 16
TEST_TIMEOUT_SECONDS = 20.0
CLIENT_CLOSED_REQUEST = 499

router = APIRouter(prefix="/providers", tags=["providers"])

DatabaseSession = Annotated[Session, Depends(get_db)]
AuthenticatedUser = Annotated[User, Depends(get_current_user)]
AppSettings = Annotated[Settings, Depends(get_settings)]


def get_server_encryptor(settings: AppSettings) -> EnvelopeEncryptor:
    if settings.key_storage_mode != "server":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Server-side key storage is disabled. Set KEY_STORAGE_MODE=server to enable it",
        )
    try:
        return build_encryptor(settings)
    except EncryptionConfigurationError:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Server-side key storage is not configured correctly",
        ) from None


ServerEncryptor = Annotated[EnvelopeEncryptor, Depends(get_server_encryptor)]


def get_optional_encryptor(settings: AppSettings) -> EnvelopeEncryptor | None:
    if settings.key_storage_mode != "server":
        return None
    try:
        return build_encryptor(settings)
    except EncryptionConfigurationError:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Server-side key storage is not configured correctly",
        ) from None


OptionalEncryptor = Annotated[EnvelopeEncryptor | None, Depends(get_optional_encryptor)]
LLM = Annotated[LLMClient, Depends(get_llm_client)]
Catalog = Annotated[ModelCatalog, Depends(get_model_catalog)]


@router.get("", response_model=ProviderRegistryResponse)
def list_supported_providers(
    user: AuthenticatedUser, settings: AppSettings
) -> ProviderRegistryResponse:
    return ProviderRegistryResponse(
        key_storage_mode=settings.key_storage_mode,
        providers=[
            ProviderInfo.model_validate(spec, from_attributes=True) for spec in list_providers()
        ],
    )


@router.get("/ollama/status", response_model=OllamaStatus)
async def ollama_status(
    user: AuthenticatedUser, api_base: Annotated[str | None, Query(max_length=1024)] = None
) -> OllamaStatus:
    """Whether Ollama answers, what it has installed, and which models suit this app."""
    try:
        config = build_llm_config("ollama", "any", api_key=None, api_base=api_base or None)
    except LLMConfigurationError as exc:
        raise HTTPException(status_code=422, detail=exc.message) from None
    assert config.api_base is not None  # Ollama has a default.
    return await check_ollama(config.api_base)


@router.get("/configs", response_model=ProviderConfigListResponse)
def list_configs(db: DatabaseSession, user: AuthenticatedUser) -> ProviderConfigListResponse:
    records = list_provider_configs(db, user.id)
    return ProviderConfigListResponse(
        items=[ProviderConfigResponse.from_record(record) for record in records]
    )


@router.post("/configs", response_model=ProviderConfigResponse, status_code=status.HTTP_201_CREATED)
def create_config(
    payload: ProviderConfigCreate,
    db: DatabaseSession,
    user: AuthenticatedUser,
    encryptor: ServerEncryptor,
) -> ProviderConfigResponse:
    try:
        record = create_provider_config(
            db,
            encryptor,
            owner_id=user.id,
            provider=payload.provider,
            name=payload.name,
            model=payload.model,
            api_key=payload.api_key.get_secret_value() if payload.api_key else None,
            base_url=payload.base_url,
        )
    except LLMConfigurationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=exc.message
        ) from None
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A configuration with this provider and name already exists",
        ) from None
    return ProviderConfigResponse.from_record(record)


@router.delete("/configs/{config_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_config(config_id: UUID, db: DatabaseSession, user: AuthenticatedUser) -> Response:
    if not delete_provider_config(db, user.id, config_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Provider configuration not found"
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/test", response_model=ProviderTestResponse)
async def test_provider(
    http_request: Request,
    selection: ProviderSelection,
    db: DatabaseSession,
    user: AuthenticatedUser,
    settings: AppSettings,
    encryptor: OptionalEncryptor,
    llm: LLM,
    catalog: Catalog,
) -> ProviderTestResponse:
    try:
        target = resolve_llm_target(
            selection,
            db=db,
            owner_id=user.id,
            key_storage_mode=settings.key_storage_mode,
            encryptor=encryptor,
        )
    except LLMConfigurationNotFoundError as exc:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=exc.message) from None
    except LLMConfigurationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=exc.message
        ) from None

    timeout_seconds = min(target.config.timeout_seconds, TEST_TIMEOUT_SECONDS)
    completion_request = CompletionRequest(
        config=target.config.model_copy(update={"timeout_seconds": timeout_seconds}),
        messages=[Message(role="user", content=TEST_PROMPT)],
        max_tokens=TEST_MAX_TOKENS,
        max_retries=0,
    )
    started = time.perf_counter()
    try:
        response = await run_cancellable(
            llm.complete(completion_request), http_request.is_disconnected
        )
    except LLMCancelledError:
        raise HTTPException(
            status_code=CLIENT_CLOSED_REQUEST, detail="The client closed the request"
        ) from None
    except LLMError as exc:
        latency_ms = round((time.perf_counter() - started) * 1000)
        diagnosis = diagnose(exc, target.spec, model=target.model, timeout_seconds=timeout_seconds)
        logger.info(
            "Provider test failed",
            extra={
                "provider": target.spec.id,
                "code": diagnosis.code,
                "status_code": exc.status_code,
                "latency_ms": latency_ms,
                "detail": exc.detail,
            },
        )
        return ProviderTestResponse(
            ok=False,
            provider=target.spec.id,
            model=target.model,
            latency_ms=latency_ms,
            error=ProviderTestError(
                code=diagnosis.code,
                message=diagnosis.message,
                status_code=exc.status_code,
                detail=None if target.spec.supports_api_base else exc.detail,
            ),
        )
    latency_ms = round((time.perf_counter() - started) * 1000)
    cost = estimate_cost(target.spec, target.model, response.usage, catalog)
    try:
        record_llm_call(
            db,
            owner_id=user.id,
            provider=target.spec.id,
            model=target.model,
            purpose="provider_test",
            usage=response.usage,
            cost=cost,
            latency_ms=latency_ms,
        )
    except SQLAlchemyError:
        db.rollback()
        logger.warning("Could not record provider test usage", extra={"provider": target.spec.id})
    return ProviderTestResponse(
        ok=True,
        provider=target.spec.id,
        model=target.model,
        latency_ms=latency_ms,
        usage=response.usage,
        cost=cost,
    )
