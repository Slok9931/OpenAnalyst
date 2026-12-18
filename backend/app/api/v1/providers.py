from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.api.v1.auth import get_current_user
from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.encryption import EncryptionConfigurationError, EnvelopeEncryptor, build_encryptor
from app.llm.errors import LLMConfigurationError
from app.llm.key_store import (
    create_provider_config,
    delete_provider_config,
    list_provider_configs,
)
from app.models import User
from app.schemas.provider import (
    ProviderConfigCreate,
    ProviderConfigListResponse,
    ProviderConfigResponse,
)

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
