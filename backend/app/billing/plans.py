"""What each plan allows. Without Razorpay keys there are no plans, and nothing is limited."""

from datetime import UTC, datetime

from fastapi import HTTPException, status
from pydantic import BaseModel

from app.core.config import Settings
from app.models import User

FREE_DATASETS = 5
FREE_DASHBOARDS = 3
FREE_UPLOAD_MB = 10


class Limits(BaseModel):
    # None means no limit.
    max_datasets: int | None
    max_dashboards: int | None
    max_upload_mb: int
    sharing: bool
    compare_models: bool
    database_import: bool


class UpgradeRequired(HTTPException):
    """The plan, not the server, is what stops this request."""

    code = "upgrade_required"

    def __init__(self, reason: str) -> None:
        super().__init__(status.HTTP_402_PAYMENT_REQUIRED, detail=f"{reason} Upgrade to Pro.")


def as_utc(moment: datetime) -> datetime:
    """SQLite gives times back without their time zone."""
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def is_pro(user: User, settings: Settings) -> bool:
    if user.expires_at is not None:
        return True  # A demo shows everything.
    if not settings.billing_enabled or user.email in settings.pro_email_list:
        return True
    return user.pro_until is not None and as_utc(user.pro_until) > datetime.now(UTC)


def free_limits(settings: Settings) -> Limits:
    return Limits(
        max_datasets=FREE_DATASETS,
        max_dashboards=FREE_DASHBOARDS,
        max_upload_mb=min(FREE_UPLOAD_MB, settings.max_upload_mb),
        sharing=False,
        compare_models=False,
        database_import=False,
    )


def pro_limits(settings: Settings) -> Limits:
    return Limits(
        max_datasets=None,
        max_dashboards=None,
        max_upload_mb=settings.max_upload_mb,
        sharing=True,
        compare_models=True,
        database_import=settings.database_connectors_enabled,
    )
