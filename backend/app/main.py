from fastapi import FastAPI

from app.api.v1 import api_router
from app.core.auth_middleware import install_auth_middleware
from app.core.config import get_settings
from app.core.logging_config import configure_logging


def create_app() -> FastAPI:
    configure_logging()
    settings = get_settings()
    application = FastAPI(title=settings.app_name, version="0.1.0")
    install_auth_middleware(application)
    application.include_router(api_router, prefix="/api/v1")
    return application


app = create_app()
