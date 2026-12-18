from uuid import UUID

from sqlalchemy.orm import Session

from app.core.encryption import EnvelopeEncryptor
from app.llm.errors import LLMConfigurationError, LLMConfigurationNotFoundError
from app.llm.key_store import get_provider_config, llm_config_from_record
from app.llm.providers import build_llm_config
from app.llm.types import LLMConfig
from app.schemas.provider import ProviderSelection


def resolve_llm_config(
    selection: ProviderSelection,
    *,
    db: Session,
    owner_id: UUID,
    key_storage_mode: str,
    encryptor: EnvelopeEncryptor | None,
) -> LLMConfig:
    if selection.config_id is None:
        assert selection.provider is not None and selection.model is not None
        return build_llm_config(
            selection.provider,
            selection.model,
            api_key=selection.api_key,
            api_base=selection.api_base,
        )
    if key_storage_mode != "server" or encryptor is None:
        raise LLMConfigurationError("Saved provider configurations require KEY_STORAGE_MODE=server")
    record = get_provider_config(db, owner_id, selection.config_id)
    if record is None:
        raise LLMConfigurationNotFoundError()
    return llm_config_from_record(record, encryptor)
