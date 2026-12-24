"""Dependencies that stop what a user's plan does not include."""

from typing import Annotated

from fastapi import Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.v1.auth import get_current_user
from app.billing.plans import Limits, UpgradeRequired, free_limits, is_pro, pro_limits
from app.core.config import Settings, get_settings
from app.core.database import get_db
from app.models import Dashboard, Dataset, User

CurrentUser = Annotated[User, Depends(get_current_user)]


def current_limits(
    user: CurrentUser, settings: Annotated[Settings, Depends(get_settings)]
) -> Limits:
    return pro_limits(settings) if is_pro(user, settings) else free_limits(settings)


PlanLimits = Annotated[Limits, Depends(current_limits)]
Database = Annotated[Session, Depends(get_db)]


def count_owned(db: Session, user: User, model: type[Dataset] | type[Dashboard]) -> int:
    return db.scalar(select(func.count()).select_from(model).where(model.owner_id == user.id)) or 0


def room_for_dataset(limits: PlanLimits, user: CurrentUser, db: Database) -> None:
    most = limits.max_datasets
    if most is not None and count_owned(db, user, Dataset) >= most:
        raise UpgradeRequired(f"The Free plan holds {most} datasets.")


def room_for_dashboard(limits: PlanLimits, user: CurrentUser, db: Database) -> None:
    most = limits.max_dashboards
    if most is not None and count_owned(db, user, Dashboard) >= most:
        raise UpgradeRequired(f"The Free plan holds {most} dashboards.")


def can_share(limits: PlanLimits) -> None:
    if not limits.sharing:
        raise UpgradeRequired("Share links are part of Pro.")


def can_compare(limits: PlanLimits) -> None:
    if not limits.compare_models:
        raise UpgradeRequired("Comparing models is part of Pro.")


def can_import_database(limits: PlanLimits) -> None:
    if not limits.database_import:
        raise UpgradeRequired("Database import is part of Pro.")


def file_too_large(limits: Limits) -> UpgradeRequired:
    return UpgradeRequired(f"The Free plan takes files up to {limits.max_upload_mb} MB.")
