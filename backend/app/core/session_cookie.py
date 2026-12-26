"""The long-lived half of a session, in a cookie that scripts on the page cannot read.

The page gets only the short-lived access token, which it keeps in memory. The cookie is sent to
the auth routes alone, so every other route still needs the token in a header, which another site
cannot add. That leaves the auth routes, which check where a request comes from.
"""

from urllib.parse import urlsplit

from fastapi import HTTPException, Request, Response, status

from app.core.config import get_settings

COOKIE_NAME = "openanalyst_session"
COOKIE_PATH = "/api/v1/auth"


def _is_https(request: Request) -> bool:
    # Behind a tunnel the server sees plain HTTP, but the browser says which address it is on.
    origin = request.headers.get("origin", "")
    return request.url.scheme == "https" or origin.startswith("https://")


def set_session(request: Request, response: Response, refresh_token: str) -> None:
    response.set_cookie(
        COOKIE_NAME,
        refresh_token,
        max_age=get_settings().refresh_token_expire_days * 24 * 60 * 60,
        path=COOKIE_PATH,
        httponly=True,
        samesite="strict",
        secure=_is_https(request),
    )


def clear_session(request: Request, response: Response) -> None:
    response.delete_cookie(
        COOKIE_NAME,
        path=COOKIE_PATH,
        httponly=True,
        samesite="strict",
        secure=_is_https(request),
    )


def check_origin(request: Request) -> None:
    """Refuse a request that a page of another address sent with the cookie of this one."""
    origin = request.headers.get("origin")
    if origin is None or origin in get_settings().cors_origin_list:
        return
    if urlsplit(origin).netloc != request.headers.get("host"):
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="This address may not do that")
