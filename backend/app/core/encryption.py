import base64
import binascii
import hashlib
import os
from collections.abc import Sequence

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

from app.core.config import Settings

TOKEN_VERSION = "oa1"
KEY_BYTES = 32
NONCE_BYTES = 12
KEY_ID_CHARS = 12
KEY_ID_DOMAIN = b"openanalyst.key-id.v1"


class EncryptionError(Exception):
    pass


class EncryptionConfigurationError(EncryptionError):
    pass


class DecryptionError(EncryptionError):
    pass


def generate_encryption_key() -> str:
    return base64.urlsafe_b64encode(os.urandom(KEY_BYTES)).decode("ascii")


def parse_encryption_key(value: str) -> bytes:
    text = value.strip()
    padded = text + "=" * (-len(text) % 4)
    for decoder in (base64.urlsafe_b64decode, base64.b64decode):
        try:
            decoded = decoder(padded)
        except (binascii.Error, ValueError):
            continue
        if len(decoded) == KEY_BYTES:
            return decoded
    raise EncryptionConfigurationError("An encryption key must be a base64-encoded 32-byte value")


def key_id(key: bytes) -> str:
    return hashlib.sha256(KEY_ID_DOMAIN + key).hexdigest()[:KEY_ID_CHARS]


def _b64encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode("ascii").rstrip("=")


def _b64decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))


def _seal(key: bytes, plaintext: bytes, context: bytes) -> bytes:
    nonce = os.urandom(NONCE_BYTES)
    return nonce + AESGCM(key).encrypt(nonce, plaintext, context)


def _open(key: bytes, sealed: bytes, context: bytes) -> bytes:
    if len(sealed) <= NONCE_BYTES:
        raise DecryptionError("The stored credential is malformed")
    return AESGCM(key).decrypt(sealed[:NONCE_BYTES], sealed[NONCE_BYTES:], context)


class EnvelopeEncryptor:
    def __init__(self, current_key: bytes, previous_keys: Sequence[bytes] = ()) -> None:
        for key in (current_key, *previous_keys):
            if len(key) != KEY_BYTES:
                raise EncryptionConfigurationError(
                    "An encryption key must be a base64-encoded 32-byte value"
                )
        self._current_key = current_key
        self._current_key_id = key_id(current_key)
        self._keys = {key_id(key): key for key in (*previous_keys, current_key)}

    @classmethod
    def from_encoded(
        cls, current_key: str, previous_keys: Sequence[str] = ()
    ) -> "EnvelopeEncryptor":
        return cls(
            parse_encryption_key(current_key),
            [parse_encryption_key(item) for item in previous_keys],
        )

    @property
    def current_key_id(self) -> str:
        return self._current_key_id

    def encrypt(self, plaintext: str, context: str) -> str:
        aad = context.encode("utf-8")
        data_key = AESGCM.generate_key(bit_length=KEY_BYTES * 8)
        wrapped_key = _seal(self._current_key, data_key, aad)
        sealed_secret = _seal(data_key, plaintext.encode("utf-8"), aad)
        return ".".join(
            (
                TOKEN_VERSION,
                self._current_key_id,
                _b64encode(wrapped_key),
                _b64encode(sealed_secret),
            )
        )

    def decrypt(self, token: str, context: str) -> str:
        sealed_secret = self._split(token)[3]
        aad = context.encode("utf-8")
        try:
            data_key = self._unwrap(token, aad)
            return _open(data_key, _b64decode(sealed_secret), aad).decode("utf-8")
        except (InvalidTag, binascii.Error, ValueError):
            raise DecryptionError("The stored credential could not be decrypted") from None

    def needs_rewrap(self, token: str) -> bool:
        return self._split(token)[1] != self._current_key_id

    def rewrap(self, token: str, context: str) -> str:
        version, _, _, sealed_secret = self._split(token)
        aad = context.encode("utf-8")
        try:
            data_key = self._unwrap(token, aad)
        except (InvalidTag, binascii.Error, ValueError):
            raise DecryptionError("The stored credential could not be decrypted") from None
        wrapped_key = _seal(self._current_key, data_key, aad)
        return ".".join((version, self._current_key_id, _b64encode(wrapped_key), sealed_secret))

    def _split(self, token: str) -> tuple[str, str, str, str]:
        parts = token.split(".")
        if len(parts) != 4 or parts[0] != TOKEN_VERSION:
            raise DecryptionError("The stored credential is malformed")
        return parts[0], parts[1], parts[2], parts[3]

    def _unwrap(self, token: str, aad: bytes) -> bytes:
        _, token_key_id, wrapped_key, _ = self._split(token)
        master_key = self._keys.get(token_key_id)
        if master_key is None:
            raise DecryptionError("The stored credential was encrypted with an unknown key")
        return _open(master_key, _b64decode(wrapped_key), aad)


def build_encryptor(settings: Settings) -> EnvelopeEncryptor:
    if settings.encryption_key is None:
        raise EncryptionConfigurationError("ENCRYPTION_KEY is not configured")
    return EnvelopeEncryptor.from_encoded(
        settings.encryption_key.get_secret_value(), settings.previous_encryption_key_list
    )


def validate_encryption_settings(settings: Settings) -> None:
    if settings.key_storage_mode == "server" or settings.encryption_key is not None:
        try:
            build_encryptor(settings)
        except EncryptionConfigurationError as exc:
            raise RuntimeError(
                f"Invalid encryption configuration: {exc}. "
                "Generate a key with: python -c "
                '"from app.core.encryption import generate_encryption_key as g; print(g())"'
            ) from None
