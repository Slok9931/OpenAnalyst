from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1 import api_router
from app.cleanup import daily_cleanup
from app.core.auth_middleware import install_auth_middleware
from app.core.config import get_settings
from app.core.encryption import validate_encryption_settings
from app.core.error_tracking import start_error_tracking
from app.core.errors import install_error_handlers
from app.core.logging_config import configure_logging
from app.core.request_limits import ApiLimitsMiddleware
from app.core.request_log import RequestLogMiddleware


def create_app() -> FastAPI:
    configure_logging()
    settings = get_settings()
    start_error_tracking(settings.sentry_dsn, settings.environment)
    validate_encryption_settings(settings)
    application = FastAPI(title=settings.app_name, version="0.1.0", lifespan=daily_cleanup)
    install_error_handlers(application)
    install_auth_middleware(application)
    application.add_middleware(
        ApiLimitsMiddleware,
        max_request_size_bytes=settings.max_request_size_mb * 1024 * 1024,
        rate_limit_requests=settings.rate_limit_requests,
        rate_limit_window_seconds=settings.rate_limit_window_seconds,
    )
    # Inside the next one, so that a browser may also read the answer to an unexpected error.
    application.add_middleware(RequestLogMiddleware)
    application.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
        expose_headers=["Content-Disposition", "X-Request-ID"],
    )
    application.include_router(api_router, prefix="/api/v1")
    return application


app = create_app()
