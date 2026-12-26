"""Remove data for good: one dataset, a whole account, or what is past its time.

SQLite does not enforce foreign keys here, so nothing relies on the database to cascade.
"""

import logging
import re
import time
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID

from pydantic import BaseModel
from sqlalchemy import ColumnElement, delete, select, update
from sqlalchemy.orm import Session

from app.models import (
    Conversation,
    Dashboard,
    DashboardItem,
    Dataset,
    Feedback,
    LLMCall,
    Message,
    Metric,
    Payment,
    ProviderConfig,
    RevokedRefreshToken,
    ShareLink,
    User,
)

logger = logging.getLogger(__name__)

# An upload is on disk before its record exists.
STRAY_FILE_AGE_SECONDS = 24 * 3600
_STORED_FILE = re.compile(
    r"\.?[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}(?:\.[0-9a-f]{32})?\.parquet(?:\.tmp)?"
)


def _files(datasets: Iterable[Dataset]) -> set[Path]:
    return {Path(path) for d in datasets for path in (d.storage_path, d.original_path) if path}


def _delete_conversations(db: Session, which: ColumnElement[bool]) -> int:
    ids = select(Conversation.id).where(which)
    messages = select(Message.id).where(Message.conversation_id.in_(ids))
    # The call log stays, for the usage page. It holds no text.
    db.execute(
        update(LLMCall).where(LLMCall.conversation_id.in_(ids)).values(conversation_id=None),
        execution_options={"synchronize_session": False},
    )
    for statement in (
        delete(Feedback).where(Feedback.message_id.in_(messages)),
        delete(Message).where(Message.conversation_id.in_(ids)),
    ):
        db.execute(statement, execution_options={"synchronize_session": False})
    found = list(db.scalars(ids))
    db.execute(delete(Conversation).where(which), execution_options={"synchronize_session": False})
    return len(found)


def delete_dataset_data(db: Session, dataset: Dataset) -> None:
    """The dataset, its files, and the rows of it that charts and answers hold."""
    files = _files([dataset])
    db.execute(delete(DashboardItem).where(DashboardItem.dataset_id == dataset.id))
    _delete_conversations(db, Conversation.dataset_id == dataset.id)
    db.execute(delete(Dataset).where(Dataset.id == dataset.id))
    db.commit()
    for file in files:
        file.unlink(missing_ok=True)


def delete_account(db: Session, user_id: UUID) -> None:
    """Everything of one user. Only the record of payments stays, without the user."""
    files = _files(db.scalars(select(Dataset).where(Dataset.owner_id == user_id)))
    boards = select(Dashboard.id).where(Dashboard.owner_id == user_id)
    quiet = {"synchronize_session": False}
    db.execute(
        update(Payment).where(Payment.owner_id == user_id).values(owner_id=None),
        execution_options=quiet,
    )
    _delete_conversations(db, Conversation.owner_id == user_id)
    for statement in (
        delete(ShareLink).where(ShareLink.dashboard_id.in_(boards)),
        delete(DashboardItem).where(DashboardItem.dashboard_id.in_(boards)),
        delete(Dashboard).where(Dashboard.owner_id == user_id),
        delete(Feedback).where(Feedback.owner_id == user_id),
        delete(LLMCall).where(LLMCall.owner_id == user_id),
        delete(Metric).where(Metric.owner_id == user_id),
        delete(ProviderConfig).where(ProviderConfig.owner_id == user_id),
        delete(Dataset).where(Dataset.owner_id == user_id),
        delete(RevokedRefreshToken).where(RevokedRefreshToken.subject_id == str(user_id)),
        delete(User).where(User.id == user_id),
    ):
        db.execute(statement, execution_options=quiet)
    db.commit()
    for file in files:
        file.unlink(missing_ok=True)


def delete_expired_accounts(db: Session) -> int:
    """Those of demo visitors, once their day is over."""
    ids = list(db.scalars(select(User.id).where(User.expires_at < datetime.now(UTC))))
    for user_id in ids:
        delete_account(db, user_id)
    return len(ids)


class CleanupReport(BaseModel):
    demo_accounts: int = 0
    sessions: int = 0
    share_links: int = 0
    usage_records: int = 0
    conversations: int = 0
    files: int = 0


def _stray_files(db: Session, folder: Path) -> list[Path]:
    """Files that no dataset uses, such as those of an upload that was cut short."""
    known = {file.resolve() for file in _files(db.scalars(select(Dataset)))}
    if not known:
        return []  # More likely the wrong or a new database than a server full of strays.
    oldest = time.time() - STRAY_FILE_AGE_SECONDS
    return [
        file
        for file in folder.iterdir()
        if _STORED_FILE.fullmatch(file.name)
        and file.resolve() not in known
        and file.stat().st_mtime < oldest
    ]


def clean_up(
    db: Session, folder: Path, *, conversation_days: int, usage_days: int
) -> CleanupReport:
    """Remove what is past its time. 0 days means forever."""
    now = datetime.now(UTC)
    report = CleanupReport(demo_accounts=delete_expired_accounts(db))
    quiet = {"synchronize_session": False}

    def remove(model: type, which: ColumnElement[bool]) -> int:
        result = db.execute(delete(model).where(which), execution_options=quiet)
        return int(getattr(result, "rowcount", 0))

    report.sessions = remove(RevokedRefreshToken, RevokedRefreshToken.expires_at < now)
    report.share_links = remove(ShareLink, ShareLink.expires_at < now)
    if usage_days:
        report.usage_records = remove(LLMCall, LLMCall.created_at < now - timedelta(usage_days))
    # Left by datasets that were deleted before their conversations went with them.
    report.conversations = _delete_conversations(db, Conversation.dataset_id.is_(None))
    if conversation_days:
        unused = Conversation.updated_at < now - timedelta(conversation_days)
        report.conversations += _delete_conversations(db, unused)
    db.commit()
    if folder.is_dir():
        for file in _stray_files(db, folder):
            file.unlink(missing_ok=True)
            report.files += 1
    logger.info("Cleaned up", extra=report.model_dump())
    return report
