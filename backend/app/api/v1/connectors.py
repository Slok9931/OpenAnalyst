"""Import data from a database or a Google Sheet as a new dataset."""

import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status

from app.api.v1.datasets import (
    AuthenticatedUser,
    DatabaseSession,
    get_max_upload_bytes,
    get_upload_storage_dir,
    store_dataset,
)
from app.api.v1.limits import (
    PlanLimits,
    can_import_database,
    file_too_large,
    room_for_dataset,
)
from app.api.v1.providers import AppSettings
from app.connectors.databases import DatabaseConnection, import_table, list_tables
from app.connectors.errors import ConnectorError, SourceTooLargeError
from app.connectors.sheets import download_sheet
from app.schemas.connector import DatabaseImport, SheetImport, TableListResponse
from app.schemas.dataset import DatasetUploadResponse

router = APIRouter(prefix="/connectors", tags=["connectors"])
StorageDir = Annotated[Path, Depends(get_upload_storage_dir)]
MaxBytes = Annotated[int, Depends(get_max_upload_bytes)]


def databases_enabled(settings: AppSettings) -> None:
    if not settings.database_connectors_enabled:
        raise HTTPException(403, detail="Database connections are turned off on this server")


@contextmanager
def _errors() -> Iterator[None]:
    try:
        yield
    except SourceTooLargeError as error:
        raise HTTPException(413, detail=str(error)) from None
    except ConnectorError as error:
        raise HTTPException(422, detail=str(error)) from None


@router.post(
    "/database/tables",
    response_model=TableListResponse,
    dependencies=[Depends(databases_enabled), Depends(can_import_database)],
)
def database_tables(body: DatabaseConnection, user: AuthenticatedUser) -> TableListResponse:
    with _errors():
        return TableListResponse(tables=list_tables(body))


@router.post(
    "/database/import",
    response_model=DatasetUploadResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[
        Depends(databases_enabled),
        Depends(can_import_database),
        Depends(room_for_dataset),
    ],
)
def import_database_table(
    body: DatabaseImport,
    db: DatabaseSession,
    user: AuthenticatedUser,
    storage_dir: StorageDir,
    max_bytes: MaxBytes,
) -> DatasetUploadResponse:
    """Copy a table. The password is used once and not saved."""
    storage_dir.mkdir(parents=True, exist_ok=True)
    with _errors(), tempfile.TemporaryDirectory(dir=storage_dir) as folder:
        file = Path(folder) / "table.parquet"
        import_table(body.connection, body.schema_name, body.table, file, max_bytes)
        return store_dataset(
            db,
            user,
            source=file,
            source_format="parquet",
            name=body.table,
            original_filename=f"{body.connection.database}.{body.schema_name}.{body.table}",
            file_format=body.connection.kind,
            storage_dir=storage_dir,
        )


@router.post(
    "/google-sheets/import",
    response_model=DatasetUploadResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(room_for_dataset)],
)
def import_google_sheet(
    body: SheetImport,
    db: DatabaseSession,
    user: AuthenticatedUser,
    storage_dir: StorageDir,
    max_bytes: MaxBytes,
    limits: PlanLimits,
) -> DatasetUploadResponse:
    """Copy a sheet that anyone with the link can view."""
    storage_dir.mkdir(parents=True, exist_ok=True)
    with _errors(), tempfile.TemporaryDirectory(dir=storage_dir) as folder:
        file = Path(folder) / "sheet.csv"
        plan_bytes = limits.max_upload_mb * 1024 * 1024
        try:
            _, title = download_sheet(body.url, file, min(max_bytes, plan_bytes))
        except SourceTooLargeError:
            if plan_bytes >= max_bytes:
                raise
            raise file_too_large(limits) from None
        return store_dataset(
            db,
            user,
            source=file,
            source_format="csv",
            name=title or "Google Sheet",
            original_filename="Google Sheets",
            file_format="google_sheets",
            storage_dir=storage_dir,
        )
