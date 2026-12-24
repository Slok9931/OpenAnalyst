from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.v1.auth import get_current_user
from app.core.database import get_db
from app.llm.call_log import summarize_usage, usage_by_day
from app.models import User
from app.schemas.usage import UsageSummaryResponse

router = APIRouter(prefix="/usage", tags=["usage"])

DatabaseSession = Annotated[Session, Depends(get_db)]
AuthenticatedUser = Annotated[User, Depends(get_current_user)]
DaysQuery = Annotated[int | None, Query(ge=1, le=3650)]


@router.get("/summary", response_model=UsageSummaryResponse)
def usage_summary(
    db: DatabaseSession, user: AuthenticatedUser, days: DaysQuery = None
) -> UsageSummaryResponse:
    since = datetime.now(UTC) - timedelta(days=days) if days is not None else None
    totals, groups = summarize_usage(db, user.id, since)
    return UsageSummaryResponse(
        since=since, totals=totals, groups=groups, days=usage_by_day(db, user.id, since)
    )
