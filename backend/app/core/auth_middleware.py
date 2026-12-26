from collections.abc import Awaitable, Callable

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

from app.core.errors import error_payload
from app.core.security import decode_token

PUBLIC_API_PATHS = {
    "/api/v1/health",
    "/api/v1/health/ready",
    "/api/v1/auth/options",
    "/api/v1/auth/register",
    "/api/v1/auth/login",
    "/api/v1/auth/refresh",
    "/api/v1/auth/logout",
    "/api/v1/demo",
    "/api/v1/billing/webhook",  # Checks its own signature.
    "/api/v1/shared",  # Checks its own token.
}


async def authenticate_api_request(
    request: Request,
    call_next: Callable[[Request], Awaitable[Response]],
) -> Response:
    path = request.url.path
    if not path.startswith("/api/v1/") or path in PUBLIC_API_PATHS or request.method == "OPTIONS":
        return await call_next(request)

    authorization = request.headers.get("Authorization", "")
    scheme, separator, token = authorization.partition(" ")
    claims = (
        decode_token(token, expected_type="access")
        if separator and scheme.lower() == "bearer"
        else None
    )
    if claims is None:
        return JSONResponse(
            status_code=401,
            content=error_payload("unauthorized", "Not authenticated"),
            headers={"WWW-Authenticate": "Bearer"},
        )

    request.state.user_id = claims["sub"]
    return await call_next(request)


def install_auth_middleware(app: FastAPI) -> None:
    app.middleware("http")(authenticate_api_request)
