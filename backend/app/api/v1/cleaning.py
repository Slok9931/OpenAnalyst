import logging
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException
from sqlalchemy.orm import Session

from app.api.v1.datasets import AuthenticatedUser, DatabaseSession, owned_dataset_file
from app.data.cleaning import ORDER, CleaningError, apply_steps, describe_step, suggest_steps
from app.data.dataset_checks import build_profile_with_checks
from app.data.file_cache import FileCache
from app.models import Dataset
from app.schemas.cleaning import (
    CleaningLogEntry,
    CleaningRequest,
    CleaningResponse,
    CleaningSuggestion,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/datasets", tags=["cleaning"])


_suggestions: FileCache[list[CleaningSuggestion]] = FileCache()


def _log(dataset: Dataset) -> list[CleaningLogEntry]:
    return [CleaningLogEntry.model_validate(entry) for entry in dataset.cleaning_log or []]


def _response(dataset: Dataset) -> CleaningResponse:
    path = Path(dataset.storage_path)
    profile = dataset.profile or build_profile_with_checks(path)
    return CleaningResponse(
        dataset_id=dataset.id,
        row_count=dataset.row_count or 0,
        column_count=dataset.column_count or 0,
        suggestions=(
            _suggestions.get(path, lambda: suggest_steps(path, profile)) if profile else []
        ),
        log=_log(dataset),
    )


def _rebuild(db: Session, dataset: Dataset, log: list[CleaningLogEntry]) -> CleaningResponse:
    """Replay `log` on the original file and make the result the dataset's data."""
    current = Path(dataset.storage_path)
    original = Path(dataset.original_path or dataset.storage_path)
    if not original.exists():
        raise HTTPException(404, detail="The original data file no longer exists")
    target = original
    if log:
        target = original.with_name(f"{dataset.id}.{uuid4().hex}.parquet")
        try:
            affected = apply_steps(original, [entry.step for entry in log], target)
        except CleaningError as error:
            raise HTTPException(422, detail=str(error)) from None
        for entry, count in zip(log, affected, strict=True):
            entry.affected = count
    try:
        profile = build_profile_with_checks(target)
        if profile is None:
            raise HTTPException(503, detail="The cleaned data could not be profiled")
        dataset.storage_path = str(target)
        dataset.original_path = str(original) if log else None
        dataset.cleaning_log = [entry.model_dump(mode="json") for entry in log]
        dataset.profile = profile
        dataset.row_count = profile["row_count"]
        dataset.column_count = profile["column_count"]
        db.commit()
    except Exception:
        db.rollback()
        if target != original:
            target.unlink(missing_ok=True)
        raise
    if current not in {original, target}:
        current.unlink(missing_ok=True)
    return _response(dataset)


@router.get("/{dataset_id}/cleaning", response_model=CleaningResponse)
def get_cleaning(
    dataset_id: UUID, db: DatabaseSession, user: AuthenticatedUser
) -> CleaningResponse:
    """Suggested fixes, and the ones applied so far."""
    dataset, _ = owned_dataset_file(db, dataset_id, user)
    return _response(dataset)


@router.post("/{dataset_id}/cleaning", response_model=CleaningResponse)
def apply_cleaning(
    dataset_id: UUID, body: CleaningRequest, db: DatabaseSession, user: AuthenticatedUser
) -> CleaningResponse:
    """Apply the steps the user approved, in an order that works."""
    dataset, _ = owned_dataset_file(db, dataset_id, user)
    steps = sorted(dict.fromkeys(body.steps), key=lambda step: ORDER.index(step.operation))
    dropped = {step.column for step in steps if step.operation == "drop_column"}
    # Other fixes for a column that is removed have nothing left to fix.
    steps = [s for s in steps if s.operation == "drop_column" or s.column not in dropped]
    now = datetime.now(UTC)
    new = [
        CleaningLogEntry(
            id=uuid4(), step=step, title=describe_step(step), affected=0, applied_at=now
        )
        for step in steps
    ]
    return _rebuild(db, dataset, [*_log(dataset), *new])


@router.delete("/{dataset_id}/cleaning/{entry_id}", response_model=CleaningResponse)
def undo_step(
    dataset_id: UUID, entry_id: UUID, db: DatabaseSession, user: AuthenticatedUser
) -> CleaningResponse:
    """Undo one step and keep the others."""
    dataset, _ = owned_dataset_file(db, dataset_id, user)
    log = _log(dataset)
    kept = [entry for entry in log if entry.id != entry_id]
    if len(kept) == len(log):
        raise HTTPException(404, detail="Cleaning step not found")
    return _rebuild(db, dataset, kept)


@router.delete("/{dataset_id}/cleaning", response_model=CleaningResponse)
def restore_original(
    dataset_id: UUID, db: DatabaseSession, user: AuthenticatedUser
) -> CleaningResponse:
    """Undo every step."""
    dataset, _ = owned_dataset_file(db, dataset_id, user)
    return _rebuild(db, dataset, [])
