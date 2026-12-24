from datetime import UTC, datetime, timedelta
from uuid import uuid4

import bcrypt
import jwt

from app.core.config import get_settings

MAX_BCRYPT_PASSWORD_BYTES = 72


def hash_password(password: str) -> str:
    password_bytes = password.encode("utf-8")
    if len(password_bytes) > MAX_BCRYPT_PASSWORD_BYTES:
        raise ValueError("Password must be at most 72 UTF-8 bytes")
    return bcrypt.hashpw(password_bytes, bcrypt.gensalt()).decode("ascii")


def verify_password(password: str, password_hash: str) -> bool:
    password_bytes = password.encode("utf-8")
    if len(password_bytes) > MAX_BCRYPT_PASSWORD_BYTES:
        return False
    try:
        return bcrypt.checkpw(password_bytes, password_hash.encode("ascii"))
    except (ValueError, TypeError):
        return False


# Compared when an account does not exist, so that the answer takes as long as for one that does.
NO_ACCOUNT_HASH = hash_password("no account has this password")


def create_token_pair(subject: str) -> dict[str, str | int]:
    settings = get_settings()
    now = datetime.now(UTC)
    access_expiry = now + timedelta(minutes=settings.access_token_expire_minutes)
    refresh_expiry = now + timedelta(days=settings.refresh_token_expire_days)

    access_token = jwt.encode(
        {"sub": subject, "type": "access", "iat": now, "exp": access_expiry},
        settings.secret_key,
        algorithm=settings.jwt_algorithm,
    )
    refresh_token = jwt.encode(
        {
            "sub": subject,
            "type": "refresh",
            "jti": str(uuid4()),
            "iat": now,
            "exp": refresh_expiry,
        },
        settings.secret_key,
        algorithm=settings.jwt_algorithm,
    )
    return {
        "access_token": access_token,
        "refresh_token": refresh_token,
        "token_type": "bearer",
        "expires_in": settings.access_token_expire_minutes * 60,
    }


def decode_token(token: str, expected_type: str) -> dict[str, object] | None:
    settings = get_settings()
    required_claims = ["exp", "iat", "sub", "type"]
    if expected_type == "refresh":
        required_claims.append("jti")
    try:
        claims = jwt.decode(
            token,
            settings.secret_key,
            algorithms=[settings.jwt_algorithm],
            options={"require": required_claims},
        )
    except jwt.InvalidTokenError:
        return None
    if claims.get("type") != expected_type or not isinstance(claims.get("sub"), str):
        return None
    return claims
