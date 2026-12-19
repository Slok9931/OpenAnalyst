from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status

from app.api.v1.auth import get_current_user
from app.llm.capabilities import ModelCatalog, get_model_capabilities, list_models
from app.llm.errors import LLMConfigurationError
from app.llm.factory import get_model_catalog
from app.llm.providers import ProviderSpec, get_provider
from app.models import User
from app.schemas.model import ModelCapabilitiesResponse, ModelListResponse

router = APIRouter(prefix="/models", tags=["models"])

AuthenticatedUser = Annotated[User, Depends(get_current_user)]
Catalog = Annotated[ModelCatalog, Depends(get_model_catalog)]
ProviderQuery = Annotated[str, Query(min_length=1, max_length=64)]
ModelQuery = Annotated[str, Query(min_length=1, max_length=255)]


def _provider_or_422(provider_id: str) -> ProviderSpec:
    try:
        return get_provider(provider_id)
    except LLMConfigurationError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=exc.message
        ) from None


@router.get("", response_model=ModelListResponse)
def list_provider_models(
    provider: ProviderQuery, catalog: Catalog, user: AuthenticatedUser
) -> ModelListResponse:
    spec = _provider_or_422(provider)
    return ModelListResponse(provider=spec.id, models=list_models(spec, catalog))


@router.get("/capabilities", response_model=ModelCapabilitiesResponse)
def read_model_capabilities(
    provider: ProviderQuery, model: ModelQuery, catalog: Catalog, user: AuthenticatedUser
) -> ModelCapabilitiesResponse:
    spec = _provider_or_422(provider)
    name = model.strip()
    if not name:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail="A model name is required"
        )
    return ModelCapabilitiesResponse(
        provider=spec.id,
        model=name,
        capabilities=get_model_capabilities(spec, name, catalog),
    )
