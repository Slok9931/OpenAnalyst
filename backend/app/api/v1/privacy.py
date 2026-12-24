"""Choose which columns of a dataset are hidden from the model."""

from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, HTTPException

from app.api.v1.datasets import AuthenticatedUser, DatabaseSession, owned_dataset_file
from app.data.pii import suggest_kind
from app.data.query_runner import read_column_types
from app.models import Dataset
from app.schemas.privacy import PrivacyColumn, PrivacyResponse, PrivacyUpdate

router = APIRouter(prefix="/datasets", tags=["privacy"])


def _describe(dataset: Dataset, path: Path) -> PrivacyResponse:
    samples = {
        column["name"]: column.get("sample_values") or []
        for column in (dataset.profile or {}).get("columns", [])
    }
    kinds = {name: suggest_kind(name, samples.get(name, [])) for name in read_column_types(path)}
    chosen = dataset.masked_columns
    return PrivacyResponse(
        enabled=chosen is not None,
        columns=[
            PrivacyColumn(
                name=name,
                suggested=kind,
                masked=kind is not None if chosen is None else name in chosen,
            )
            for name, kind in kinds.items()
        ],
    )


@router.get("/{dataset_id}/privacy", response_model=PrivacyResponse)
def get_privacy(dataset_id: UUID, db: DatabaseSession, user: AuthenticatedUser) -> PrivacyResponse:
    """Whether masking is on. While it is off, `masked` holds the suggested columns."""
    return _describe(*owned_dataset_file(db, dataset_id, user))


@router.put("/{dataset_id}/privacy", response_model=PrivacyResponse)
def update_privacy(
    dataset_id: UUID, body: PrivacyUpdate, db: DatabaseSession, user: AuthenticatedUser
) -> PrivacyResponse:
    dataset, path = owned_dataset_file(db, dataset_id, user)
    unknown = set(body.columns) - set(read_column_types(path))
    if unknown:
        raise HTTPException(422, detail=f"Unknown columns: {', '.join(sorted(unknown))}")
    dataset.masked_columns = sorted(set(body.columns)) if body.enabled else None
    db.commit()
    return _describe(dataset, path)
