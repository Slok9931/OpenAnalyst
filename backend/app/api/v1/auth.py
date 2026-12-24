from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, Response, Security, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.billing.plans import as_utc
from app.core.config import get_settings
from app.core.database import get_db
from app.core.login_guard import login_guard
from app.core.security import (
    NO_ACCOUNT_HASH,
    create_token_pair,
    decode_token,
    hash_password,
    verify_password,
)
from app.data.lifecycle import delete_account
from app.models import RevokedRefreshToken, User
from app.schemas.auth import (
    Credentials,
    CurrentUserResponse,
    DeleteAccountRequest,
    RefreshRequest,
    SignInOptions,
    TokenResponse,
)

router = APIRouter(prefix="/auth", tags=["auth"])
bearer_scheme = HTTPBearer(auto_error=False)
DatabaseSession = Annotated[Session, Depends(get_db)]
BearerCredentials = Annotated[
    HTTPAuthorizationCredentials | None,
    Security(bearer_scheme),
]


def get_current_user(
    request: Request,
    db: DatabaseSession,
    credentials: BearerCredentials,
) -> User:
    user_id = getattr(request.state, "user_id", None)
    try:
        user_uuid = UUID(user_id) if isinstance(user_id, str) else None
    except ValueError:
        user_uuid = None
    user = db.get(User, user_uuid) if user_uuid is not None else None
    expired = user is not None and user.expires_at and as_utc(user.expires_at) < datetime.now(UTC)
    if user is None or not user.is_active or expired:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or inactive user",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


@router.get("/me", response_model=CurrentUserResponse)
def current_user(user: Annotated[User, Depends(get_current_user)]) -> User:
    return user


@router.get("/options", response_model=SignInOptions)
def sign_in_options() -> SignInOptions:
    """What the sign-in page may offer."""
    settings = get_settings()
    return SignInOptions(registration=settings.registration_enabled, demo=settings.demo_mode)


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
def register(credentials: Credentials, db: DatabaseSession) -> TokenResponse:
    if not get_settings().registration_enabled:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN, detail="New accounts are closed on this server"
        )
    email = str(credentials.email).lower()
    existing_user = db.scalar(select(User).where(User.email == email))
    if existing_user is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Email is already registered"
        )

    user = User(email=email, password_hash=hash_password(credentials.password))
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Email is already registered"
        ) from None
    db.refresh(user)
    return TokenResponse(**create_token_pair(str(user.id)))


def check_not_guessing(request: Request, email: str) -> str:
    """The address the request came from, unless it failed too often."""
    address = request.client.host if request.client else "unknown"
    if wait := login_guard.seconds_to_wait(email, address):
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many failed sign-ins. Try again in a few minutes.",
            headers={"Retry-After": str(wait)},
        )
    return address


@router.post("/login", response_model=TokenResponse)
def login(credentials: Credentials, request: Request, db: DatabaseSession) -> TokenResponse:
    email = str(credentials.email).lower()
    address = check_not_guessing(request, email)
    user = db.scalar(select(User).where(User.email == email))
    matches = verify_password(credentials.password, user.password_hash if user else NO_ACCOUNT_HASH)
    if user is None or not user.is_active or not matches:
        login_guard.failed(email, address)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    login_guard.succeeded(email, address)
    return TokenResponse(**create_token_pair(str(user.id)))


def revoke_refresh_token(claims: dict[str, object], db: Session) -> None:
    jti = str(claims["jti"])
    existing = db.get(RevokedRefreshToken, jti)
    if existing is None:
        expiry = datetime.fromtimestamp(float(claims["exp"]), UTC)
        db.add(
            RevokedRefreshToken(
                jti=jti,
                subject_id=str(claims["sub"]),
                expires_at=expiry,
            )
        )
        db.commit()


@router.post("/refresh", response_model=TokenResponse)
def refresh_tokens(request: RefreshRequest, db: DatabaseSession) -> TokenResponse:
    claims = decode_token(request.refresh_token, expected_type="refresh")
    if claims is None or db.get(RevokedRefreshToken, str(claims["jti"])) is not None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired refresh token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    revoke_refresh_token(claims, db)
    try:
        user = db.get(User, UUID(str(claims["sub"])))
    except ValueError:
        user = None
    if user is None or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="Invalid or inactive user")
    return TokenResponse(**create_token_pair(str(user.id)))


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(request: RefreshRequest, db: DatabaseSession) -> Response:
    claims = decode_token(request.refresh_token, expected_type="refresh")
    if claims is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired refresh token",
            headers={"WWW-Authenticate": "Bearer"},
        )
    revoke_refresh_token(claims, db)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/delete-account", status_code=status.HTTP_204_NO_CONTENT)
def delete_my_account(
    body: DeleteAccountRequest,
    request: Request,
    db: DatabaseSession,
    user: Annotated[User, Depends(get_current_user)],
) -> Response:
    """Delete the account and everything in it, for good."""
    address = check_not_guessing(request, user.email)
    if not verify_password(body.password, user.password_hash):
        login_guard.failed(user.email, address)
        # Not 401, which would tell the browser to renew the session.
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="That is not your password")
    delete_account(db, user.id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
