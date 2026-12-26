import logging
import shutil
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.v1.auth import get_current_user
from app.core.config import get_settings
from app.core.database import get_db

MIN_FREE_BYTES = 500 * 1024 * 1024

router = APIRouter(tags=["health"])
logger = logging.getLogger(__name__)


@router.get("/health")
def health() -> dict[str, str]:
    """The process answers."""
    return {"status": "ok", "name": "OpenAnalyst"}


@router.get("/health/ready")
def ready(db: Annotated[Session, Depends(get_db)]) -> dict[str, str]:
    """The app can do its work: the database answers and there is room for files."""
    try:
        db.execute(text("SELECT 1"))
    except SQLAlchemyError:
        logger.exception("The database does not answer")
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail="Not ready") from None
    folder = get_settings().upload_storage_dir.resolve()
    while not folder.exists():  # Made with the first upload.
        folder = folder.parent
    if shutil.disk_usage(folder).free < MIN_FREE_BYTES:
        logger.error("The disk is almost full")
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, detail="Not ready")
    return {"status": "ready"}


class ClientError(BaseModel):
    message: str = Field(max_length=2000)
    stack: str = Field(default="", max_length=8000)
    path: str = Field(default="", max_length=300)


@router.post(
    "/client-errors",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(get_current_user)],
)
def report_client_error(body: ClientError) -> None:
    """A page crashed in someone's browser."""
    logger.error(
        "A page crashed",
        extra={"client_message": body.message, "client_stack": body.stack, "page": body.path},
    )
