import os
import tempfile
import zipfile
from collections.abc import Mapping
from pathlib import Path
from typing import Annotated
from uuid import UUID, uuid4

import duckdb
from fastapi import APIRouter, Depends, File, HTTPException, Query, UploadFile, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.v1.auth import get_current_user
from app.core.config import get_settings
from app.core.database import get_db
from app.data.dataset_checks import build_profile_with_checks
from app.data.duckdb_store import DatasetConversionError, convert_to_parquet
from app.models import Dataset, User
from app.schemas.dataset import (
    DatasetColumnsResponse,
    DatasetColumnsUpdateRequest,
    DatasetListResponse,
    DatasetSummaryItem,
    DatasetUploadResponse,
)

router = APIRouter(prefix="/datasets", tags=["datasets"])

CHUNK_SIZE = 1024 * 1024
DatabaseSession = Annotated[Session, Depends(get_db)]
AuthenticatedUser = Annotated[User, Depends(get_current_user)]
UploadedFile = Annotated[UploadFile, File(...)]

ALLOWED_MIME_TYPES = {
    ".csv": {"text/csv", "application/csv", "application/vnd.ms-excel", "text/plain"},
    ".xlsx": {
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "application/zip",
    },
    ".xls": {"application/vnd.ms-excel"},
    ".json": {"application/json", "text/json"},
    ".parquet": {"application/vnd.apache.parquet"},
}
GENERIC_MIME_TYPES = {"application/octet-stream", "binary/octet-stream", ""}
OLE_COMPOUND_FILE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"


def get_upload_storage_dir() -> Path:
    return get_settings().upload_storage_dir


def get_max_upload_bytes() -> int:
    return get_settings().max_upload_mb * 1024 * 1024


def _safe_filename(filename: str | None) -> str:
    if not filename:
        return "upload"
    name = filename.replace("\\", "/").rsplit("/", maxsplit=1)[-1]
    name = name.strip().strip(".")
    return name[:255] or "upload"


def _validate_mime_type(extension: str, content_type: str | None) -> None:
    mime_type = (content_type or "").split(";", maxsplit=1)[0].strip().lower()
    if mime_type not in GENERIC_MIME_TYPES and mime_type not in ALLOWED_MIME_TYPES[extension]:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail="File content type does not match its file extension",
        )


def _validate_file_content(path: Path, extension: str, size: int) -> None:
    with path.open("rb") as stored_file:
        header = stored_file.read(8192)
        if extension == ".xlsx":
            try:
                with zipfile.ZipFile(stored_file) as archive:
                    names = set(archive.namelist())
            except (OSError, zipfile.BadZipFile):
                names = set()
            if "[Content_Types].xml" not in names or "xl/workbook.xml" not in names:
                raise HTTPException(status_code=415, detail="Invalid XLSX file")
        elif extension == ".xls" and not header.startswith(OLE_COMPOUND_FILE_MAGIC):
            raise HTTPException(status_code=415, detail="Invalid XLS file")
        elif extension == ".parquet":
            if size < 8 or not header.startswith(b"PAR1"):
                raise HTTPException(status_code=415, detail="Invalid Parquet file")
            stored_file.seek(-4, os.SEEK_END)
            if stored_file.read(4) != b"PAR1":
                raise HTTPException(status_code=415, detail="Invalid Parquet file")
        elif extension == ".json":
            try:
                prefix = header.decode("utf-8-sig").lstrip()
            except UnicodeDecodeError as error:
                raise HTTPException(status_code=415, detail="Invalid JSON file") from error
            if not prefix.startswith(("{", "[", '"', "-")) and not prefix[:1].isdigit():
                raise HTTPException(status_code=415, detail="Invalid JSON file")
        elif extension == ".csv":
            if b"\x00" in header:
                raise HTTPException(status_code=415, detail="Invalid CSV file")
            try:
                header.decode("utf-8-sig")
            except UnicodeDecodeError:
                try:
                    header.decode("cp1252")
                except UnicodeDecodeError as error:
                    raise HTTPException(status_code=415, detail="Invalid CSV file") from error


@router.get("", response_model=DatasetListResponse)
def list_datasets(
    db: DatabaseSession,
    user: AuthenticatedUser,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> DatasetListResponse:
    total = (
        db.scalar(select(func.count()).select_from(Dataset).where(Dataset.owner_id == user.id)) or 0
    )
    datasets = db.scalars(
        select(Dataset)
        .where(Dataset.owner_id == user.id)
        .order_by(Dataset.created_at.desc(), Dataset.id.desc())
        .offset(offset)
        .limit(limit)
    ).all()
    items = [
        DatasetSummaryItem(
            id=dataset.id,
            name=dataset.name,
            original_filename=dataset.original_filename,
            file_format=dataset.file_format,
            file_size_bytes=dataset.file_size_bytes,
            row_count=dataset.row_count or 0,
            column_count=dataset.column_count or 0,
            has_profile=dataset.profile is not None,
            created_at=dataset.created_at,
            updated_at=dataset.updated_at,
        )
        for dataset in datasets
    ]
    return DatasetListResponse(items=items, total=int(total), limit=limit, offset=offset)


@router.post("", response_model=DatasetUploadResponse, status_code=status.HTTP_201_CREATED)
def upload_dataset(
    file: UploadedFile,
    db: DatabaseSession,
    user: AuthenticatedUser,
    storage_dir: Annotated[Path, Depends(get_upload_storage_dir)],
    max_upload_bytes: Annotated[int, Depends(get_max_upload_bytes)],
) -> DatasetUploadResponse:
    original_filename = _safe_filename(file.filename)
    extension = Path(original_filename).suffix.lower()
    if extension not in ALLOWED_MIME_TYPES:
        raise HTTPException(status_code=415, detail="Unsupported file type")
    _validate_mime_type(extension, file.content_type)

    storage_dir.mkdir(parents=True, exist_ok=True)
    temp_path: Path | None = None
    converted_path: Path | None = None
    stored_path: Path | None = None
    file_size = 0
    prefix = f"{uuid4().hex}_"
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb", dir=storage_dir, prefix=prefix, suffix=extension, delete=False
        ) as output:
            temp_path = Path(output.name)
            while chunk := file.file.read(CHUNK_SIZE):
                file_size += len(chunk)
                if file_size > max_upload_bytes:
                    raise HTTPException(
                        status_code=413, detail="Uploaded file exceeds the size limit"
                    )
                output.write(chunk)

        if file_size == 0:
            raise HTTPException(status_code=400, detail="Uploaded file is empty")
        _validate_file_content(temp_path, extension, file_size)

        dataset_id = uuid4()
        converted_path = storage_dir / f".{dataset_id}.parquet.tmp"
        try:
            converted = convert_to_parquet(temp_path, extension[1:], converted_path)
        except DatasetConversionError as error:
            raise HTTPException(
                status_code=422, detail="Uploaded dataset could not be parsed"
            ) from error
        stored_path = storage_dir / f"{dataset_id}.parquet"
        os.replace(converted.path, stored_path)
        converted_path = None
        profile = build_profile_with_checks(stored_path)

        dataset = Dataset(
            id=dataset_id,
            owner_id=user.id,
            name=Path(original_filename).stem[:255] or "Untitled dataset",
            original_filename=original_filename,
            storage_path=str(stored_path),
            file_format=extension[1:],
            file_size_bytes=file_size,
            row_count=converted.row_count,
            column_count=converted.column_count,
            profile=profile,
        )
        db.add(dataset)
        db.commit()
        db.refresh(dataset)
        return DatasetUploadResponse(
            id=dataset.id,
            name=dataset.name,
            original_filename=dataset.original_filename,
            file_format=dataset.file_format,
            file_size_bytes=dataset.file_size_bytes,
            row_count=dataset.row_count or 0,
            column_count=dataset.column_count or 0,
            created_at=dataset.created_at,
        )
    except Exception:
        db.rollback()
        if stored_path is not None:
            stored_path.unlink(missing_ok=True)
        raise
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
        if converted_path is not None:
            converted_path.unlink(missing_ok=True)
        file.file.close()


def _get_owned_dataset(db: Session, dataset_id: UUID, user: User) -> Dataset:
    dataset = db.get(Dataset, dataset_id)
    if dataset is None or dataset.owner_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dataset not found")
    return dataset


def _known_dataset_columns(dataset: Dataset) -> set[str] | None:
    if isinstance(dataset.profile, dict) and isinstance(dataset.profile.get("columns"), list):
        names = {
            column["name"]
            for column in dataset.profile["columns"]
            if isinstance(column, dict) and isinstance(column.get("name"), str)
        }
        if names:
            return names
    parquet_path = Path(dataset.storage_path)
    if not parquet_path.exists():
        return None
    connection = duckdb.connect(database=":memory:")
    try:
        cursor = connection.execute(
            "SELECT * FROM read_parquet(?) WHERE false",
            [str(parquet_path.resolve())],
        )
        description = cursor.description or []
        return {str(column[0]) for column in description}
    finally:
        connection.close()


def _merge_annotations(
    existing: Mapping[str, str] | None,
    updates: Mapping[str, str | None] | None,
) -> dict[str, str]:
    merged = dict(existing or {})
    if updates is None:
        return merged
    for key, value in updates.items():
        if value is None:
            merged.pop(key, None)
        else:
            merged[key] = value
    return merged


@router.get("/{dataset_id}/columns", response_model=DatasetColumnsResponse)
def get_dataset_columns(
    dataset_id: UUID,
    db: DatabaseSession,
    user: AuthenticatedUser,
) -> DatasetColumnsResponse:
    dataset = _get_owned_dataset(db, dataset_id, user)
    return DatasetColumnsResponse(
        dataset_id=dataset.id,
        descriptions=dict(dataset.column_descriptions or {}),
        metrics=dict(dataset.metrics or {}),
        updated_at=dataset.updated_at,
    )


@router.patch("/{dataset_id}/columns", response_model=DatasetColumnsResponse)
def update_dataset_columns(
    dataset_id: UUID,
    payload: DatasetColumnsUpdateRequest,
    db: DatabaseSession,
    user: AuthenticatedUser,
) -> DatasetColumnsResponse:
    dataset = _get_owned_dataset(db, dataset_id, user)
    existing_descriptions = dict(dataset.column_descriptions or {})

    if payload.descriptions is not None:
        known_columns = _known_dataset_columns(dataset)
        if known_columns is not None:
            unknown = [
                column_name
                for column_name, description in payload.descriptions.items()
                if column_name not in known_columns
                and not (description is None and column_name in existing_descriptions)
            ]
            if unknown:
                raise HTTPException(
                    status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail=f"Unknown dataset column(s): {', '.join(sorted(unknown))}",
                )
        dataset.column_descriptions = _merge_annotations(
            existing_descriptions, payload.descriptions
        )

    if payload.metrics is not None:
        dataset.metrics = _merge_annotations(dataset.metrics, payload.metrics)

    if payload.descriptions is not None or payload.metrics is not None:
        db.commit()
        db.refresh(dataset)

    return DatasetColumnsResponse(
        dataset_id=dataset.id,
        descriptions=dict(dataset.column_descriptions or {}),
        metrics=dict(dataset.metrics or {}),
        updated_at=dataset.updated_at,
    )
