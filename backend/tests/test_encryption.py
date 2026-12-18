import base64
import json
import logging
from typing import Any

import pytest

from app.core.config import Settings
from app.core.encryption import (
    DecryptionError,
    EncryptionConfigurationError,
    EnvelopeEncryptor,
    build_encryptor,
    generate_encryption_key,
    key_id,
    parse_encryption_key,
    validate_encryption_settings,
)
from app.core.logging_config import JsonRedactingFormatter

SECRET = "sk-proj-AbCdEfGhIjKlMnOpQrStUvWxYz0123456789"
CONTEXT = "provider_config:owner-1:config-1"


def make_encryptor(*previous: str) -> EnvelopeEncryptor:
    return EnvelopeEncryptor.from_encoded(generate_encryption_key(), list(previous))


def test_generated_keys_are_32_bytes_and_unique() -> None:
    first, second = generate_encryption_key(), generate_encryption_key()

    assert first != second
    assert len(parse_encryption_key(first)) == 32


def test_round_trip_returns_the_original_secret() -> None:
    encryptor = make_encryptor()

    token = encryptor.encrypt(SECRET, CONTEXT)

    assert encryptor.decrypt(token, CONTEXT) == SECRET


def test_round_trip_supports_unicode_and_long_secrets() -> None:
    encryptor = make_encryptor()
    secret = "ключ-密钥-🔑" * 200

    assert encryptor.decrypt(encryptor.encrypt(secret, CONTEXT), CONTEXT) == secret


def test_token_never_contains_the_plaintext_in_any_encoding() -> None:
    encryptor = make_encryptor()

    token = encryptor.encrypt(SECRET, CONTEXT)

    assert SECRET not in token
    assert base64.urlsafe_b64encode(SECRET.encode()).decode().rstrip("=") not in token
    assert SECRET[:12] not in token
    assert token.startswith("oa1.")
    assert len(token.split(".")) == 4


def test_every_encryption_uses_fresh_randomness() -> None:
    encryptor = make_encryptor()

    tokens = {encryptor.encrypt(SECRET, CONTEXT) for _ in range(20)}

    assert len(tokens) == 20
    assert len({token.split(".")[2] for token in tokens}) == 20


def test_ciphertext_is_bound_to_its_context() -> None:
    encryptor = make_encryptor()
    token = encryptor.encrypt(SECRET, CONTEXT)

    with pytest.raises(DecryptionError):
        encryptor.decrypt(token, "provider_config:owner-2:config-1")
    with pytest.raises(DecryptionError):
        encryptor.decrypt(token, "")


def test_other_master_key_cannot_decrypt() -> None:
    token = make_encryptor().encrypt(SECRET, CONTEXT)

    with pytest.raises(DecryptionError):
        make_encryptor().decrypt(token, CONTEXT)


@pytest.mark.parametrize("part", [2, 3])
def test_tampering_with_any_part_is_detected(part: int) -> None:
    encryptor = make_encryptor()
    pieces = encryptor.encrypt(SECRET, CONTEXT).split(".")
    raw = bytearray(base64.urlsafe_b64decode(pieces[part] + "=" * (-len(pieces[part]) % 4)))
    raw[-1] ^= 0x01
    pieces[part] = base64.urlsafe_b64encode(bytes(raw)).decode().rstrip("=")

    with pytest.raises(DecryptionError):
        encryptor.decrypt(".".join(pieces), CONTEXT)


@pytest.mark.parametrize(
    "token",
    ["", "garbage", "oa1.only.three", "oa2.a.b.c", "oa1.a.b.c.d", "oa1.a.!!!.???", "oa1..."],
)
def test_malformed_tokens_raise_decryption_error(token: str) -> None:
    with pytest.raises(DecryptionError):
        make_encryptor().decrypt(token, CONTEXT)


def test_decryption_errors_reveal_nothing_sensitive() -> None:
    encryptor = make_encryptor()
    token = encryptor.encrypt(SECRET, CONTEXT)

    with pytest.raises(DecryptionError) as caught:
        encryptor.decrypt(token, "wrong-context")

    assert SECRET not in str(caught.value)
    assert token not in str(caught.value)
    assert caught.value.__cause__ is None


def test_unknown_master_key_id_is_reported_as_decryption_error() -> None:
    token = make_encryptor().encrypt(SECRET, CONTEXT)

    with pytest.raises(DecryptionError) as caught:
        make_encryptor().decrypt(token, CONTEXT)

    assert caught.value.args


def test_rotation_old_tokens_still_decrypt_with_previous_key() -> None:
    old_key = generate_encryption_key()
    old = EnvelopeEncryptor.from_encoded(old_key)
    token = old.encrypt(SECRET, CONTEXT)
    rotated = EnvelopeEncryptor.from_encoded(generate_encryption_key(), [old_key])

    assert rotated.needs_rewrap(token) is True
    assert rotated.decrypt(token, CONTEXT) == SECRET


def test_rewrap_moves_to_the_new_key_without_touching_the_ciphertext() -> None:
    old_key, new_key = generate_encryption_key(), generate_encryption_key()
    token = EnvelopeEncryptor.from_encoded(old_key).encrypt(SECRET, CONTEXT)
    rotated = EnvelopeEncryptor.from_encoded(new_key, [old_key])

    rewrapped = rotated.rewrap(token, CONTEXT)

    assert rewrapped != token
    assert rewrapped.split(".")[3] == token.split(".")[3]
    assert rewrapped.split(".")[1] == rotated.current_key_id
    assert rotated.needs_rewrap(rewrapped) is False
    assert EnvelopeEncryptor.from_encoded(new_key).decrypt(rewrapped, CONTEXT) == SECRET


def test_rewrapped_token_cannot_be_read_with_the_retired_key_alone() -> None:
    old_key, new_key = generate_encryption_key(), generate_encryption_key()
    token = EnvelopeEncryptor.from_encoded(old_key).encrypt(SECRET, CONTEXT)
    rewrapped = EnvelopeEncryptor.from_encoded(new_key, [old_key]).rewrap(token, CONTEXT)

    with pytest.raises(DecryptionError):
        EnvelopeEncryptor.from_encoded(old_key).decrypt(rewrapped, CONTEXT)


def test_rewrap_rejects_wrong_context() -> None:
    encryptor = make_encryptor()
    token = encryptor.encrypt(SECRET, CONTEXT)

    with pytest.raises(DecryptionError):
        encryptor.rewrap(token, "other")


def test_current_tokens_do_not_need_rewrapping() -> None:
    encryptor = make_encryptor()

    assert encryptor.needs_rewrap(encryptor.encrypt(SECRET, CONTEXT)) is False


def test_key_id_is_stable_and_does_not_expose_the_key() -> None:
    key = parse_encryption_key(generate_encryption_key())

    assert key_id(key) == key_id(key)
    assert len(key_id(key)) == 12
    assert key.hex() not in key_id(key)


def test_parse_accepts_standard_urlsafe_and_unpadded_base64() -> None:
    raw = bytes(range(32))
    encodings = [
        base64.b64encode(raw).decode(),
        base64.urlsafe_b64encode(raw).decode(),
        base64.urlsafe_b64encode(raw).decode().rstrip("="),
        "  " + base64.b64encode(raw).decode() + "\n",
    ]

    assert all(parse_encryption_key(value) == raw for value in encodings)


@pytest.mark.parametrize(
    "value",
    [
        "",
        "short",
        "not base64 at all!!",
        base64.b64encode(b"x" * 16).decode(),
        base64.b64encode(b"x" * 64).decode(),
    ],
)
def test_parse_rejects_bad_keys_without_echoing_them(value: str) -> None:
    with pytest.raises(EncryptionConfigurationError) as caught:
        parse_encryption_key(value)

    assert value.strip() == "" or value not in str(caught.value)


def test_encryptor_rejects_wrong_sized_raw_keys() -> None:
    with pytest.raises(EncryptionConfigurationError):
        EnvelopeEncryptor(b"too short")
    with pytest.raises(EncryptionConfigurationError):
        EnvelopeEncryptor(b"x" * 32, [b"short"])


def make_settings(**values: Any) -> Settings:
    return Settings(_env_file=None, **values)


def test_blank_encryption_settings_mean_unset() -> None:
    settings = make_settings(encryption_key="  ", encryption_key_previous="")

    assert settings.encryption_key is None
    assert settings.previous_encryption_key_list == []


def test_previous_keys_are_split_on_commas() -> None:
    first, second = generate_encryption_key(), generate_encryption_key()

    settings = make_settings(encryption_key_previous=f" {first} , {second},, ")

    assert settings.previous_encryption_key_list == [first, second]


def test_settings_repr_hides_encryption_keys() -> None:
    key = generate_encryption_key()

    settings = make_settings(encryption_key=key, encryption_key_previous=key)

    assert key not in repr(settings)
    assert key not in str(settings.model_dump())
    assert key not in settings.model_dump_json()


def test_build_encryptor_uses_current_and_previous_settings() -> None:
    old_key, new_key = generate_encryption_key(), generate_encryption_key()
    token = EnvelopeEncryptor.from_encoded(old_key).encrypt(SECRET, CONTEXT)

    encryptor = build_encryptor(
        make_settings(encryption_key=new_key, encryption_key_previous=old_key)
    )

    assert encryptor.decrypt(token, CONTEXT) == SECRET


def test_build_encryptor_requires_a_key() -> None:
    with pytest.raises(EncryptionConfigurationError):
        build_encryptor(make_settings())


def test_startup_check_allows_browser_mode_without_a_key() -> None:
    validate_encryption_settings(make_settings(key_storage_mode="browser"))


def test_startup_check_requires_a_key_in_server_mode() -> None:
    with pytest.raises(RuntimeError) as caught:
        validate_encryption_settings(make_settings(key_storage_mode="server"))

    assert "ENCRYPTION_KEY" in str(caught.value)
    assert "generate_encryption_key" in str(caught.value)


@pytest.mark.parametrize("mode", ["browser", "server"])
def test_startup_check_rejects_malformed_keys_without_echoing_them(mode: str) -> None:
    bad = "definitely-not-a-valid-key-but-secret"

    with pytest.raises(RuntimeError) as caught:
        validate_encryption_settings(make_settings(key_storage_mode=mode, encryption_key=bad))

    assert bad not in str(caught.value)
    assert caught.value.__cause__ is None


def test_startup_check_rejects_a_malformed_previous_key() -> None:
    with pytest.raises(RuntimeError):
        validate_encryption_settings(
            make_settings(
                key_storage_mode="server",
                encryption_key=generate_encryption_key(),
                encryption_key_previous="broken",
            )
        )


def test_startup_check_accepts_a_valid_server_configuration() -> None:
    validate_encryption_settings(
        make_settings(key_storage_mode="server", encryption_key=generate_encryption_key())
    )


@pytest.mark.parametrize(
    "message",
    [
        "ENCRYPTION_KEY=abcdefghijklmnopqrstuvwxyz0123456789ABCDEFG=",
        "encryption_key_previous: abcdefghijklmnopqrstuvwxyz0123456789ABCDEFG=",
        'config {"encryption_key": "abcdefghijklmnopqrstuvwxyz0123456789ABCDEFG="}',
    ],
)
def test_logs_redact_encryption_keys(message: str) -> None:
    record = logging.LogRecord("t", logging.INFO, __file__, 1, message, (), None)
    record.encryption_key = "abcdefghijklmnopqrstuvwxyz0123456789ABCDEFG="

    formatted = JsonRedactingFormatter().format(record)

    assert "abcdefghijklmnopqrstuvwxyz0123456789ABCDEFG" not in formatted
    assert json.loads(formatted)["encryption_key"] == "[REDACTED]"
