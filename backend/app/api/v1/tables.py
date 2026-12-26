"""Load the further datasets of a question, and check that the user may read each one."""

from collections.abc import Mapping, Sequence
from pathlib import Path
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from app.data.query_runner import read_column_types
from app.data.tables import OtherTable, name_tables
from app.llm.replies import TABLE_NAME
from app.models import Dataset, User

HIDES_DATA = (
    "Datasets with hidden personal data cannot be combined with others yet. "
    "Ask about each one on its own."
)


def load_tables(db: Session, user: User, tables: Mapping[str, UUID]) -> dict[str, OtherTable]:
    """The datasets behind the names in a saved query."""
    loaded = {}
    for name, dataset_id in tables.items():
        dataset = db.get(Dataset, dataset_id)
        path = Path(dataset.storage_path) if dataset else None
        if dataset is None or path is None or dataset.owner_id != user.id or not path.exists():
            raise HTTPException(
                status.HTTP_404_NOT_FOUND, detail=f'The dataset behind "{name}" was not found'
            )
        loaded[name] = OtherTable(
            id=dataset.id,
            title=dataset.name,
            path=path,
            columns=read_column_types(path),
            profile=dataset.profile,
            descriptions=dataset.column_descriptions,
        )
    return loaded


def choose_tables(
    db: Session, user: User, main: Dataset, also: Sequence[UUID]
) -> dict[str, OtherTable]:
    """Name the datasets that a question may use next to the open one."""
    ids = [dataset_id for dataset_id in dict.fromkeys(also) if dataset_id != main.id]
    if not ids:
        return {}
    datasets = [db.get(Dataset, dataset_id) for dataset_id in ids]
    owned = [item for item in datasets if item is not None and item.owner_id == user.id]
    if len(owned) != len(ids):
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Dataset not found")
    # Masking follows the columns of one dataset. Mixed queries could show what it hides.
    if any(item.masked_columns is not None for item in (main, *owned)):
        raise HTTPException(422, detail=HIDES_DATA)
    names = name_tables([item.name for item in owned], taken=(TABLE_NAME,))
    return load_tables(db, user, dict(zip(names, ids, strict=True)))
