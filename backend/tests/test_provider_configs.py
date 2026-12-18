import logging
from collections.abc import Iterator
from typing import Any
from uuid import UUID, uuid4

import litellm
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.core.encryption import EnvelopeEncryptor, generate_encryption_key
from app.llm import (
    CompletionRequest,
    LiteLLMClient,
    LLMConfigurationError,
    LLMConfigurationNotFoundError,
    Message,
)
from app.llm.key_store import (
    create_provider_config,
    get_provider_config,
    key_context,
    rewrap_provider_configs,
)
from app.llm.resolver import resolve_llm_config
from app.main import app
from app.models import ProviderConfig, User
from app.schemas.provider import ProviderSelection

API_KEY = "gsk_serverStoredKey1234567890abcdefXYZ"
OTHER_KEY = "sk-ant-api03-anotherUsersKey1234567890abcdef"
BASE = "/api/v1/providers/configs"


@pytest.fixture
def master_key() -> str:
    return generate_encryption_key()


@pytest.fixture
def server_mode(master_key: str) -> Iterator[Settings]:
    settings = Settings(_env_file=None, key_storage_mode="server", encryption_key=master_key)
    app.dependency_overrides[get_settings] = lambda: settings
    yield settings
    app.dependency_overrides.pop(get_settings, None)


@pytest.fixture
def browser_mode() -> Iterator[Settings]:
    settings = Settings(_env_file=None, key_storage_mode="browser")
    app.dependency_overrides[get_settings] = lambda: settings
    yield settings
    app.dependency_overrides.pop(get_settings, None)


@pytest.fixture
def db(client: TestClient) -> Iterator[Session]:
    session = next(app.dependency_overrides[get_db]())
    yield session
    session.close()


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


def register(client: TestClient, email: str) -> tuple[dict[str, str], UUID]:
    response = client.post(
        "/api/v1/auth/register", json={"email": email, "password": "a-strong-password"}
    )
    assert response.status_code == 201, response.text
    headers = {"Authorization": f"Bearer {response.json()['access_token']}"}
    me = client.get("/api/v1/auth/me", headers=headers)
    return headers, UUID(me.json()["id"])


def payload(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "provider": "groq",
        "name": "work",
        "model": "llama-3.1-8b-instant",
        "api_key": API_KEY,
    }
    body.update(overrides)
    return body


def raw_column(db: Session, config_id: str) -> str | None:
    row = db.execute(
        text("SELECT encrypted_api_key FROM provider_configs WHERE id = :id"),
        {"id": UUID(config_id).hex},
    ).one()
    return row[0]


def test_endpoints_require_authentication(client: TestClient, server_mode: Settings) -> None:
    assert client.get(BASE).status_code == 401
    assert client.post(BASE, json=payload()).status_code == 401
    assert client.delete(f"{BASE}/{uuid4()}").status_code == 401


def test_create_is_rejected_in_browser_mode(client: TestClient, browser_mode: Settings) -> None:
    headers, _ = register(client, "browser@example.com")

    response = client.post(BASE, json=payload(), headers=headers)

    assert response.status_code == 409
    assert "KEY_STORAGE_MODE=server" in response.json()["error"]["message"]
    assert API_KEY not in response.text


def test_create_reports_a_misconfigured_server_without_leaking(
    client: TestClient,
) -> None:
    broken = Settings(_env_file=None, key_storage_mode="server")
    app.dependency_overrides[get_settings] = lambda: broken
    headers, _ = register(client, "broken@example.com")

    response = client.post(BASE, json=payload(), headers=headers)

    assert response.status_code == 500
    assert API_KEY not in response.text


def test_create_stores_only_ciphertext_and_never_returns_the_key(
    client: TestClient, server_mode: Settings, db: Session
) -> None:
    headers, _ = register(client, "owner@example.com")

    response = client.post(BASE, json=payload(), headers=headers)

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["has_api_key"] is True
    assert body["provider"] == "groq"
    assert "api_key" not in body and "encrypted_api_key" not in body
    assert API_KEY not in response.text
    stored = raw_column(db, body["id"])
    assert stored is not None and stored.startswith("oa1.")
    assert API_KEY not in stored
    dump = " ".join(
        str(value) for row in db.execute(text("SELECT * FROM provider_configs")) for value in row
    )
    assert API_KEY not in dump
    assert API_KEY[:10] not in dump


def test_list_returns_only_the_callers_configs_without_secrets(
    client: TestClient, server_mode: Settings
) -> None:
    owner, _ = register(client, "list-owner@example.com")
    other, _ = register(client, "list-other@example.com")
    client.post(BASE, json=payload(name="a"), headers=owner)
    client.post(
        BASE, json=payload(name="b", provider="anthropic", api_key=OTHER_KEY), headers=owner
    )
    client.post(BASE, json=payload(name="theirs"), headers=other)

    response = client.get(BASE, headers=owner)

    assert response.status_code == 200
    names = sorted(item["name"] for item in response.json()["items"])
    assert names == ["a", "b"]
    assert API_KEY not in response.text and OTHER_KEY not in response.text


def test_keyless_providers_are_stored_without_ciphertext(
    client: TestClient, server_mode: Settings, db: Session
) -> None:
    headers, _ = register(client, "ollama@example.com")

    response = client.post(
        BASE,
        json={
            "provider": "ollama",
            "name": "local",
            "model": "llama3.1",
            "base_url": "http://gpu:11434/",
        },
        headers=headers,
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["has_api_key"] is False
    assert body["base_url"] == "http://gpu:11434"
    assert raw_column(db, body["id"]) is None


def test_default_base_urls_and_placeholder_keys_are_not_persisted(
    client: TestClient, server_mode: Settings, db: Session
) -> None:
    headers, _ = register(client, "defaults@example.com")

    ollama = client.post(
        BASE, json={"provider": "ollama", "name": "o", "model": "m"}, headers=headers
    ).json()
    compat = client.post(
        BASE,
        json={
            "provider": "openai_compatible",
            "name": "c",
            "model": "m",
            "base_url": "http://x:1/v1",
        },
        headers=headers,
    ).json()

    assert ollama["base_url"] is None
    assert compat["has_api_key"] is False
    assert raw_column(db, compat["id"]) is None


@pytest.mark.parametrize(
    "overrides",
    [
        {"api_key": None},
        {"api_key": "   "},
        {"provider": "skynet"},
        {"model": "  "},
        {"base_url": "https://example.test/v1"},
        {"provider": "openai_compatible", "api_key": None, "base_url": "ftp://x"},
        {"provider": "openai_compatible", "api_key": None, "base_url": "https://u:p@x.test"},
    ],
)
def test_invalid_configurations_are_rejected_without_echoing_the_key(
    client: TestClient, server_mode: Settings, overrides: dict[str, Any]
) -> None:
    headers, _ = register(client, "invalid@example.com")

    response = client.post(BASE, json=payload(**overrides), headers=headers)

    assert response.status_code in (409, 422), response.text
    assert API_KEY not in response.text


def test_unknown_fields_and_oversized_values_fail_validation(
    client: TestClient, server_mode: Settings
) -> None:
    headers, _ = register(client, "shape@example.com")

    assert client.post(BASE, json=payload(extra="x"), headers=headers).status_code == 422
    assert client.post(BASE, json=payload(name="n" * 200), headers=headers).status_code == 422
    assert client.post(BASE, json=payload(name=""), headers=headers).status_code == 422


def test_duplicate_name_for_same_provider_conflicts_but_other_users_can_reuse_it(
    client: TestClient, server_mode: Settings
) -> None:
    first, _ = register(client, "dup-a@example.com")
    second, _ = register(client, "dup-b@example.com")

    assert client.post(BASE, json=payload(), headers=first).status_code == 201
    conflict = client.post(BASE, json=payload(), headers=first)
    assert conflict.status_code == 409
    assert API_KEY not in conflict.text
    assert client.post(BASE, json=payload(), headers=second).status_code == 201


def test_delete_removes_the_record_and_is_owner_scoped(
    client: TestClient, server_mode: Settings, db: Session
) -> None:
    owner, _ = register(client, "del-owner@example.com")
    intruder, _ = register(client, "del-intruder@example.com")
    config_id = client.post(BASE, json=payload(), headers=owner).json()["id"]

    assert client.delete(f"{BASE}/{config_id}", headers=intruder).status_code == 404
    assert client.get(BASE, headers=owner).json()["items"] != []
    assert client.delete(f"{BASE}/{config_id}", headers=owner).status_code == 204
    assert client.get(BASE, headers=owner).json()["items"] == []
    assert db.execute(text("SELECT count(*) FROM provider_configs")).scalar_one() == 0
    assert client.delete(f"{BASE}/{config_id}", headers=owner).status_code == 404


def test_users_can_list_and_delete_stored_keys_after_switching_to_browser_mode(
    client: TestClient, master_key: str
) -> None:
    server = Settings(_env_file=None, key_storage_mode="server", encryption_key=master_key)
    app.dependency_overrides[get_settings] = lambda: server
    headers, _ = register(client, "switch@example.com")
    config_id = client.post(BASE, json=payload(), headers=headers).json()["id"]

    browser = Settings(_env_file=None, key_storage_mode="browser")
    app.dependency_overrides[get_settings] = lambda: browser

    assert len(client.get(BASE, headers=headers).json()["items"]) == 1
    assert client.delete(f"{BASE}/{config_id}", headers=headers).status_code == 204


def test_api_key_never_reaches_logs_while_saving(
    client: TestClient, server_mode: Settings, caplog: pytest.LogCaptureFixture
) -> None:
    headers, _ = register(client, "logs@example.com")

    with caplog.at_level(logging.DEBUG):
        client.post(BASE, json=payload(), headers=headers)
        client.post(BASE, json=payload(provider="skynet"), headers=headers)
        client.get(BASE, headers=headers)

    assert API_KEY not in caplog.text


def test_validation_errors_do_not_echo_the_submitted_key(
    client: TestClient, server_mode: Settings
) -> None:
    headers, _ = register(client, "echo@example.com")

    response = client.post(BASE, json=payload(name=""), headers=headers)

    assert response.status_code == 422
    assert API_KEY not in response.text


def make_record(
    db: Session, encryptor: EnvelopeEncryptor, owner_id: UUID, **overrides: Any
) -> ProviderConfig:
    values: dict[str, Any] = {
        "owner_id": owner_id,
        "provider": "groq",
        "name": "n",
        "model": "llama-3.1-8b-instant",
        "api_key": API_KEY,
        "base_url": None,
    }
    values.update(overrides)
    return create_provider_config(db, encryptor, **values)


def resolve(
    selection: ProviderSelection,
    db: Session,
    owner_id: UUID,
    mode: str = "server",
    encryptor: EnvelopeEncryptor | None = None,
):
    return resolve_llm_config(
        selection, db=db, owner_id=owner_id, key_storage_mode=mode, encryptor=encryptor
    )


def test_resolver_builds_config_from_per_request_key_in_both_modes(
    client: TestClient, db: Session
) -> None:
    selection = ProviderSelection(provider="groq", model="llama-3.1-8b", api_key=API_KEY)

    for mode in ("browser", "server"):
        config = resolve(selection, db, uuid4(), mode)
        assert config.model == "groq/llama-3.1-8b"
        assert config.api_key is not None and config.api_key.get_secret_value() == API_KEY


def test_resolver_per_request_config_requires_a_key_for_hosted_providers(
    client: TestClient, db: Session
) -> None:
    with pytest.raises(LLMConfigurationError):
        resolve(ProviderSelection(provider="openai", model="gpt-4o-mini"), db, uuid4(), "browser")


def test_resolver_decrypts_saved_config_for_its_owner(
    client: TestClient, db: Session, master_key: str
) -> None:
    encryptor = EnvelopeEncryptor.from_encoded(master_key)
    _, owner_id = register(client, "resolver@example.com")
    record = make_record(db, encryptor, owner_id, base_url=None)

    config = resolve(ProviderSelection(config_id=record.id), db, owner_id, encryptor=encryptor)

    assert config.model == "groq/llama-3.1-8b-instant"
    assert config.api_key is not None and config.api_key.get_secret_value() == API_KEY
    assert API_KEY not in repr(config)


def test_resolver_does_not_expose_other_users_configs(
    client: TestClient, db: Session, master_key: str
) -> None:
    encryptor = EnvelopeEncryptor.from_encoded(master_key)
    _, owner_id = register(client, "res-owner@example.com")
    _, intruder_id = register(client, "res-intruder@example.com")
    record = make_record(db, encryptor, owner_id)

    with pytest.raises(LLMConfigurationNotFoundError):
        resolve(ProviderSelection(config_id=record.id), db, intruder_id, encryptor=encryptor)
    with pytest.raises(LLMConfigurationNotFoundError):
        resolve(ProviderSelection(config_id=uuid4()), db, owner_id, encryptor=encryptor)


def test_resolver_refuses_saved_configs_outside_server_mode(
    client: TestClient, db: Session, master_key: str
) -> None:
    encryptor = EnvelopeEncryptor.from_encoded(master_key)
    _, owner_id = register(client, "res-mode@example.com")
    record = make_record(db, encryptor, owner_id)

    with pytest.raises(LLMConfigurationError):
        resolve(ProviderSelection(config_id=record.id), db, owner_id, "browser", encryptor)
    with pytest.raises(LLMConfigurationError):
        resolve(ProviderSelection(config_id=record.id), db, owner_id, "server", None)


def test_ciphertext_copied_to_another_record_cannot_be_decrypted(
    client: TestClient, db: Session, master_key: str
) -> None:
    encryptor = EnvelopeEncryptor.from_encoded(master_key)
    _, victim_id = register(client, "victim@example.com")
    _, attacker_id = register(client, "attacker@example.com")
    stolen = make_record(db, encryptor, victim_id)
    forged = make_record(db, encryptor, attacker_id, api_key="sk-placeholder-value-0000", name="f")
    forged.encrypted_api_key = stolen.encrypted_api_key
    db.commit()

    with pytest.raises(LLMConfigurationError) as caught:
        resolve(ProviderSelection(config_id=forged.id), db, attacker_id, encryptor=encryptor)

    assert API_KEY not in str(caught.value)


def test_decrypt_failure_after_key_loss_gives_a_clear_error(
    client: TestClient, db: Session, master_key: str
) -> None:
    _, owner_id = register(client, "lost-key@example.com")
    record = make_record(db, EnvelopeEncryptor.from_encoded(master_key), owner_id)
    wrong = EnvelopeEncryptor.from_encoded(generate_encryption_key())

    with pytest.raises(LLMConfigurationError) as caught:
        resolve(ProviderSelection(config_id=record.id), db, owner_id, encryptor=wrong)

    assert "Save the provider configuration again" in caught.value.message


def test_rotation_rewraps_every_record_and_keeps_keys_usable(
    client: TestClient, db: Session
) -> None:
    old_key, new_key = generate_encryption_key(), generate_encryption_key()
    old = EnvelopeEncryptor.from_encoded(old_key)
    _, owner_id = register(client, "rotate@example.com")
    first = make_record(db, old, owner_id, name="one")
    second = make_record(db, old, owner_id, name="two", api_key=OTHER_KEY, provider="anthropic")
    keyless = make_record(
        db, old, owner_id, name="three", provider="ollama", api_key=None, model="m"
    )
    before = {first.id: first.encrypted_api_key, second.id: second.encrypted_api_key}
    rotated = EnvelopeEncryptor.from_encoded(new_key, [old_key])

    assert rewrap_provider_configs(db, rotated) == 2
    assert rewrap_provider_configs(db, rotated) == 0

    db.expire_all()
    only_new = EnvelopeEncryptor.from_encoded(new_key)
    for record, secret in ((first, API_KEY), (second, OTHER_KEY)):
        assert record.encrypted_api_key != before[record.id]
        assert (
            only_new.decrypt(record.encrypted_api_key or "", key_context(owner_id, record.id))
            == secret
        )
    assert keyless.encrypted_api_key is None
    fetched = get_provider_config(db, owner_id, first.id)
    assert fetched is not None


def test_selection_requires_exactly_one_source() -> None:
    config_id = uuid4()

    assert ProviderSelection(config_id=config_id).config_id == config_id
    for bad in (
        {},
        {"provider": "openai"},
        {"model": "gpt-4o"},
        {"config_id": config_id, "provider": "openai"},
        {"config_id": config_id, "api_key": "sk-abcdefghijklmnop"},
        {"config_id": config_id, "model": "x"},
        {"provider": "openai", "model": "x", "surprise": 1},
    ):
        with pytest.raises(ValidationError):
            ProviderSelection(**bad)


def test_selection_hides_the_api_key_in_repr_and_validation_errors() -> None:
    selection = ProviderSelection(provider="groq", model="m", api_key=API_KEY)

    assert API_KEY not in repr(selection)
    assert API_KEY not in selection.model_dump_json()
    with pytest.raises(ValidationError) as caught:
        ProviderSelection(config_id=uuid4(), api_key=API_KEY)
    assert API_KEY not in str(caught.value)


@pytest.mark.anyio
async def test_saved_config_drives_the_llm_client_end_to_end(
    client: TestClient, db: Session, master_key: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    encryptor = EnvelopeEncryptor.from_encoded(master_key)
    _, owner_id = register(client, "e2e@example.com")
    record = make_record(db, encryptor, owner_id)
    calls: list[dict[str, Any]] = []
    real = litellm.acompletion

    async def fake(**call: Any) -> Any:
        calls.append(call)
        return await real(**call, mock_response="pong")

    monkeypatch.setattr(litellm, "acompletion", fake)
    config = resolve(ProviderSelection(config_id=record.id), db, owner_id, encryptor=encryptor)

    response = await LiteLLMClient().complete(
        CompletionRequest(config=config, messages=[Message(role="user", content="ping")])
    )

    assert response.content == "pong"
    assert calls[0]["api_key"] == API_KEY
    assert calls[0]["model"] == "groq/llama-3.1-8b-instant"


def test_user_deletion_cascades_to_stored_keys(
    client: TestClient, db: Session, master_key: str
) -> None:
    encryptor = EnvelopeEncryptor.from_encoded(master_key)
    _, owner_id = register(client, "cascade@example.com")
    make_record(db, encryptor, owner_id)

    user = db.get(User, owner_id)
    assert user is not None
    db.delete(user)
    db.commit()

    assert db.execute(text("SELECT count(*) FROM provider_configs")).scalar_one() == 0
