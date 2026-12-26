from datetime import UTC, datetime, timedelta
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Cookie, Depends, HTTPException, Request, Response, Security, status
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
from app.core.session_cookie import COOKIE_NAME, check_origin, clear_session, set_session
from app.data.lifecycle import delete_account
from app.models import RevokedRefreshToken, User
from app.schemas.auth import (
    Credentials,
    CurrentUserResponse,
    DeleteAccountRequest,
    SignInOptions,
    TokenResponse,
)

REUSE_GRACE = timedelta(seconds=30)

router = APIRouter(prefix="/auth", tags=["auth"])
SessionCookie = Annotated[str | None, Cookie(alias=COOKIE_NAME)]
bearer_scheme = HTTPBearer(auto_error=False)
DatabaseSession = Annotated[Session, Depends(get_db)]
BearerCredentials = Annotated[
    HTTPAuthorizationCredentials | None,
    Security(bearer_scheme),
]


def start_session(request: Request, response: Response, user_id: str) -> TokenResponse:
    tokens = create_token_pair(user_id)
    set_session(request, response, str(tokens["refresh_token"]))
    return TokenResponse(
        access_token=str(tokens["access_token"]), expires_in=int(tokens["expires_in"])
    )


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
def register(
    credentials: Credentials, request: Request, response: Response, db: DatabaseSession
) -> TokenResponse:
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
    return start_session(request, response, str(user.id))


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
def login(
    credentials: Credentials, request: Request, response: Response, db: DatabaseSession
) -> TokenResponse:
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
    return start_session(request, response, str(user.id))


def _revoke(claims: dict[str, object], db: Session, reusable_until: datetime | None) -> None:
    """Without `reusable_until` the token is dead at once, also if it was just renewed."""
    jti = str(claims["jti"])
    revoked = db.get(RevokedRefreshToken, jti)
    if revoked is None:
        revoked = RevokedRefreshToken(
            jti=jti,
            subject_id=str(claims["sub"]),
            expires_at=datetime.fromtimestamp(float(str(claims["exp"])), UTC),
        )
        db.add(revoked)
    elif reusable_until is not None:
        return  # Using it again does not make it last longer.
    revoked.reusable_until = reusable_until
    try:
        db.commit()
    except IntegrityError:  # Another tab renewed the same token at this moment.
        db.rollback()
        if reusable_until is None:
            _revoke(claims, db, None)


def _usable(claims: dict[str, object], db: Session) -> bool:
    revoked = db.get(RevokedRefreshToken, str(claims["jti"]))
    if revoked is None:
        return True
    until = revoked.reusable_until
    return until is not None and as_utc(until) > datetime.now(UTC)


@router.post("/refresh", response_model=TokenResponse, dependencies=[Depends(check_origin)])
def refresh_session(
    request: Request, response: Response, db: DatabaseSession, session: SessionCookie = None
) -> TokenResponse:
    """Renew the session in the cookie, and give the page a new access token."""
    claims = decode_token(session, expected_type="refresh") if session else None
    if claims is None or not _usable(claims, db):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Your session has ended. Sign in again.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    # The answer can get lost, for example when a page is reloaded twice.
    _revoke(claims, db, datetime.now(UTC) + REUSE_GRACE)
    try:
        user = db.get(User, UUID(str(claims["sub"])))
    except ValueError:
        user = None
    if user is None or not user.is_active:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="Invalid or inactive user")
    return start_session(request, response, str(user.id))


@router.post(
    "/logout", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(check_origin)]
)
def logout(request: Request, db: DatabaseSession, session: SessionCookie = None) -> Response:
    claims = decode_token(session, expected_type="refresh") if session else None
    if claims is not None:
        _revoke(claims, db, None)
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    clear_session(request, response)
    return response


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
    response = Response(status_code=status.HTTP_204_NO_CONTENT)
    clear_session(request, response)
    return response
