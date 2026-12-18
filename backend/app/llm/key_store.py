from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.encryption import DecryptionError, EnvelopeEncryptor
from app.llm.errors import LLMConfigurationError
from app.llm.providers import build_llm_config
from app.llm.types import LLMConfig
from app.models import ProviderConfig


def key_context(owner_id: UUID, config_id: UUID) -> str:
    return f"provider_config:{owner_id}:{config_id}"


def create_provider_config(
    db: Session,
    encryptor: EnvelopeEncryptor,
    *,
    owner_id: UUID,
    provider: str,
    name: str,
    model: str,
    api_key: str | None,
    base_url: str | None,
) -> ProviderConfig:
    validated = build_llm_config(provider, model, api_key=api_key, api_base=base_url)
    config_id = uuid4()
    clean_key = api_key.strip() if api_key else ""
    record = ProviderConfig(
        id=config_id,
        owner_id=owner_id,
        provider=provider.strip().lower(),
        name=name.strip(),
        model=model.strip(),
        encrypted_api_key=(
            encryptor.encrypt(clean_key, key_context(owner_id, config_id)) if clean_key else None
        ),
        base_url=validated.api_base if base_url and base_url.strip() else None,
    )
    db.add(record)
    db.commit()
    db.refresh(record)
    return record


def list_provider_configs(db: Session, owner_id: UUID) -> list[ProviderConfig]:
    statement = (
        select(ProviderConfig)
        .where(ProviderConfig.owner_id == owner_id)
        .order_by(ProviderConfig.created_at.desc(), ProviderConfig.name)
    )
    return list(db.scalars(statement))


def get_provider_config(db: Session, owner_id: UUID, config_id: UUID) -> ProviderConfig | None:
    record = db.get(ProviderConfig, config_id)
    if record is None or record.owner_id != owner_id:
        return None
    return record


def delete_provider_config(db: Session, owner_id: UUID, config_id: UUID) -> bool:
    record = get_provider_config(db, owner_id, config_id)
    if record is None:
        return False
    db.delete(record)
    db.commit()
    return True


def decrypt_api_key(record: ProviderConfig, encryptor: EnvelopeEncryptor) -> str | None:
    if record.encrypted_api_key is None:
        return None
    return encryptor.decrypt(record.encrypted_api_key, key_context(record.owner_id, record.id))


def llm_config_from_record(record: ProviderConfig, encryptor: EnvelopeEncryptor) -> LLMConfig:
    try:
        api_key = decrypt_api_key(record, encryptor)
    except DecryptionError:
        raise LLMConfigurationError(
            "The saved API key could not be decrypted. Save the provider configuration again."
        ) from None
    return build_llm_config(
        record.provider, record.model, api_key=api_key, api_base=record.base_url
    )


def rewrap_provider_configs(db: Session, encryptor: EnvelopeEncryptor) -> int:
    rewrapped = 0
    for record in db.scalars(select(ProviderConfig)):
        token = record.encrypted_api_key
        if token is not None and encryptor.needs_rewrap(token):
            record.encrypted_api_key = encryptor.rewrap(
                token, key_context(record.owner_id, record.id)
            )
            rewrapped += 1
    db.commit()
    return rewrapped
