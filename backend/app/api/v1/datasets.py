import codecs
import gzip
import logging
import os
import tempfile
import zipfile
import zlib
from collections.abc import Mapping
from contextlib import nullcontext
from pathlib import Path
from typing import Annotated
from uuid import UUID, uuid4

import duckdb
from fastapi import APIRouter, Depends, File, HTTPException, Query, Response, UploadFile, status
from fastapi.responses import FileResponse
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.v1.auth import get_current_user
from app.api.v1.limits import PlanLimits, file_too_large, room_for_dataset
from app.billing.plans import Limits
from app.core.config import get_settings
from app.core.database import get_db
from app.data.chart_data import build_chart_data
from app.data.csv_loader import CsvLoadError, detect_encoding
from app.data.dataset_checks import build_profile_with_checks
from app.data.duckdb_store import (
    DatasetConversionError,
    DatasetTooLargeError,
    convert_to_parquet,
)
from app.data.json_values import json_value
from app.data.lifecycle import delete_dataset_data
from app.exports.files import attachment
from app.models import Dataset, User
from app.schemas.dataset import (
    DatasetColumnItem,
    DatasetColumnsResponse,
    DatasetColumnsUpdateRequest,
    DatasetDetailResponse,
    DatasetListResponse,
    DatasetPreviewColumn,
    DatasetPreviewResponse,
    DatasetProfileResponse,
    DatasetSummaryItem,
    DatasetUploadResponse,
)
from app.schemas.dataset_charts import DatasetChartsResponse
from app.schemas.dataset_checks import DatasetChecks
from app.schemas.profile import DatasetProfile, SemanticType

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/datasets", tags=["datasets"])

CHUNK_SIZE = 1024 * 1024
DatabaseSession = Annotated[Session, Depends(get_db)]
AuthenticatedUser = Annotated[User, Depends(get_current_user)]
UploadedFile = Annotated[UploadFile, File(...)]

ALLOWED_MIME_TYPES = {
    ".csv": {"text/csv", "application/csv", "application/vnd.ms-excel", "text/plain"},
    ".csv.gz": {"application/gzip", "application/x-gzip"},
    ".tsv": {"text/tab-separated-values", "text/plain"},
    ".xlsx": {
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "application/zip",
    },
    ".xls": {"application/vnd.ms-excel"},
    ".json": {"application/json", "text/json"},
    ".jsonl": {"application/jsonl", "application/x-jsonlines", "application/json", "text/plain"},
    ".ndjson": {"application/x-ndjson", "application/ndjson", "application/json", "text/plain"},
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


def _check_upload_size(size: int, max_upload_bytes: int, limits: Limits) -> None:
    if size > max_upload_bytes:
        raise HTTPException(status_code=413, detail="Uploaded file exceeds the size limit")
    if size > limits.max_upload_mb * 1024 * 1024:
        raise file_too_large(limits)


def _validate_file_content(path: Path, extension: str, size: int) -> None:
    with path.open("rb") as stored_file:
        header = stored_file.read(65536)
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
        elif extension in (".json", ".jsonl", ".ndjson"):
            try:
                prefix = header.decode("utf-8-sig").lstrip()
            except UnicodeDecodeError as error:
                raise HTTPException(status_code=415, detail="Invalid JSON file") from error
            if not prefix.startswith(("{", "[", '"', "-")) and not prefix[:1].isdigit():
                raise HTTPException(status_code=415, detail="Invalid JSON file")
        elif extension in (".csv", ".tsv"):
            invalid = f"Invalid {extension[1:].upper()} file"
            try:
                encoding = detect_encoding(header)
                decoder = codecs.getincrementaldecoder(encoding)()
                decoded = decoder.decode(header, final=size <= len(header))
            except (CsvLoadError, LookupError, UnicodeDecodeError) as error:
                raise HTTPException(status_code=415, detail=invalid) from error
            if any(ord(char) < 32 and char not in ("\r", "\n", "\t") for char in decoded):
                raise HTTPException(status_code=415, detail=invalid)


def _to_summary_item(dataset: Dataset) -> DatasetSummaryItem:
    return DatasetSummaryItem(
        id=dataset.id,
        name=dataset.name,
        original_filename=dataset.original_filename,
        file_format=dataset.file_format,
        file_size_bytes=dataset.file_size_bytes,
        row_count=dataset.row_count or 0,
        column_count=dataset.column_count or 0,
        has_profile=dataset.profile is not None,
        masks_personal_data=dataset.masked_columns is not None,
        created_at=dataset.created_at,
        updated_at=dataset.updated_at,
    )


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
    items = [_to_summary_item(dataset) for dataset in datasets]
    return DatasetListResponse(items=items, total=int(total), limit=limit, offset=offset)


def store_dataset(
    db: Session,
    user: User,
    *,
    source: Path,
    source_format: str,
    name: str,
    original_filename: str,
    file_format: str,
    storage_dir: Path,
) -> DatasetUploadResponse:
    """Convert a file to Parquet, profile it and add it to the user's datasets."""
    dataset_id = uuid4()
    stored_path = storage_dir / f"{dataset_id}.parquet"
    converted_path = storage_dir / f".{dataset_id}.parquet.tmp"
    try:
        try:
            converted = convert_to_parquet(source, source_format, converted_path)
        except DatasetTooLargeError as error:
            raise HTTPException(status_code=413, detail=str(error)) from error
        except CsvLoadError as error:
            # Says what is wrong with the file, such as the row that does not fit.
            raise HTTPException(status_code=422, detail=str(error)) from error
        except DatasetConversionError as error:
            raise HTTPException(
                status_code=422, detail="Uploaded dataset could not be parsed"
            ) from error
        os.replace(converted.path, stored_path)
        dataset = Dataset(
            id=dataset_id,
            owner_id=user.id,
            name=name[:255] or "Untitled dataset",
            original_filename=original_filename[:255],
            storage_path=str(stored_path),
            file_format=file_format,
            file_size_bytes=source.stat().st_size,
            row_count=converted.row_count,
            column_count=converted.column_count,
            profile=build_profile_with_checks(stored_path),
        )
        db.add(dataset)
        db.commit()
        db.refresh(dataset)
    except Exception:
        db.rollback()
        stored_path.unlink(missing_ok=True)
        raise
    finally:
        converted_path.unlink(missing_ok=True)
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


@router.post(
    "",
    response_model=DatasetUploadResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(room_for_dataset)],
)
def upload_dataset(
    file: UploadedFile,
    db: DatabaseSession,
    user: AuthenticatedUser,
    storage_dir: Annotated[Path, Depends(get_upload_storage_dir)],
    max_upload_bytes: Annotated[int, Depends(get_max_upload_bytes)],
    limits: PlanLimits,
) -> DatasetUploadResponse:
    original_filename = _safe_filename(file.filename)
    compressed = original_filename.lower().endswith(".csv.gz")
    filename = Path(original_filename[:-3] if compressed else original_filename)
    extension = filename.suffix.lower()
    if extension not in ALLOWED_MIME_TYPES:
        raise HTTPException(status_code=415, detail="Unsupported file type")
    _validate_mime_type(".csv.gz" if compressed else extension, file.content_type)

    storage_dir.mkdir(parents=True, exist_ok=True)
    temp_path: Path | None = None
    file_size = 0
    prefix = f"{uuid4().hex}_"
    try:
        # Check the compressed upload too. The loop below counts the unpacked CSV.
        if compressed and file.size is not None:
            _check_upload_size(file.size, max_upload_bytes, limits)
        stream = (
            gzip.GzipFile(fileobj=file.file, mode="rb") if compressed else nullcontext(file.file)
        )
        with (
            tempfile.NamedTemporaryFile(
                mode="wb", dir=storage_dir, prefix=prefix, suffix=extension, delete=False
            ) as output,
            stream as source,
        ):
            temp_path = Path(output.name)
            try:
                while chunk := source.read(CHUNK_SIZE):
                    file_size += len(chunk)
                    _check_upload_size(file_size, max_upload_bytes, limits)
                    output.write(chunk)
            except (gzip.BadGzipFile, EOFError, zlib.error) as error:
                raise HTTPException(status_code=415, detail="Invalid gzip file") from error

        if file_size == 0:
            raise HTTPException(status_code=400, detail="Uploaded file is empty")
        _validate_file_content(temp_path, extension, file_size)

        return store_dataset(
            db,
            user,
            source=temp_path,
            source_format=extension[1:],
            name=filename.stem,
            original_filename=original_filename,
            file_format=extension[1:],
            storage_dir=storage_dir,
        )
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)
        file.file.close()


def _get_owned_dataset(db: Session, dataset_id: UUID, user: User) -> Dataset:
    dataset = db.get(Dataset, dataset_id)
    if dataset is None or dataset.owner_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dataset not found")
    return dataset


def owned_dataset_file(db: Session, dataset_id: UUID, user: User) -> tuple[Dataset, Path]:
    dataset = _get_owned_dataset(db, dataset_id, user)
    path = Path(dataset.storage_path)
    if not path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dataset file not found")
    return dataset, path


def _known_dataset_columns(dataset: Dataset) -> set[str] | None:
    items = _dataset_column_items(dataset, {})
    return {item.name for item in items} if items else None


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


@router.get("/{dataset_id}", response_model=DatasetDetailResponse)
def get_dataset(
    dataset_id: UUID,
    db: DatabaseSession,
    user: AuthenticatedUser,
) -> DatasetDetailResponse:
    dataset = _get_owned_dataset(db, dataset_id, user)
    summary = _to_summary_item(dataset)
    return DatasetDetailResponse(
        **summary.model_dump(),
        descriptions=dict(dataset.column_descriptions or {}),
        metrics=dict(dataset.metrics or {}),
    )


@router.delete("/{dataset_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_dataset(
    dataset_id: UUID,
    db: DatabaseSession,
    user: AuthenticatedUser,
) -> Response:
    dataset = _get_owned_dataset(db, dataset_id, user)
    delete_dataset_data(db, dataset)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{dataset_id}/download", response_class=FileResponse)
def download_dataset(
    dataset_id: UUID, db: DatabaseSession, user: AuthenticatedUser
) -> FileResponse:
    """The dataset as Parquet, which exported notebooks and scripts read."""
    dataset, path = owned_dataset_file(db, dataset_id, user)
    return FileResponse(
        path,
        media_type="application/vnd.apache.parquet",
        headers=attachment(dataset.name, "parquet"),
    )


@router.get("/{dataset_id}/preview", response_model=DatasetPreviewResponse)
def preview_dataset(
    dataset_id: UUID,
    db: DatabaseSession,
    user: AuthenticatedUser,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> DatasetPreviewResponse:
    dataset = _get_owned_dataset(db, dataset_id, user)
    parquet_path = Path(dataset.storage_path)
    if not parquet_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dataset file not found")

    resolved_path = str(parquet_path.resolve())
    connection = duckdb.connect(database=":memory:")
    try:
        described = connection.execute(
            "DESCRIBE SELECT * FROM read_parquet(?)",
            [resolved_path],
        ).fetchall()
        columns = [DatasetPreviewColumn(name=str(row[0]), dtype=str(row[1])) for row in described]
        column_names = [column.name for column in columns]

        if dataset.row_count is not None:
            total_rows = dataset.row_count
        else:
            count_row = connection.execute(
                "SELECT COUNT(*) FROM read_parquet(?)",
                [resolved_path],
            ).fetchone()
            total_rows = int(count_row[0]) if count_row is not None else 0

        raw_rows = connection.execute(
            "SELECT * FROM read_parquet(?) LIMIT ? OFFSET ?",
            [resolved_path, limit, offset],
        ).fetchall()
        rows = [
            {name: json_value(value) for name, value in zip(column_names, row, strict=True)}
            for row in raw_rows
        ]
        return DatasetPreviewResponse(
            dataset_id=dataset.id,
            columns=columns,
            rows=rows,
            total_rows=total_rows,
            limit=limit,
            offset=offset,
        )
    finally:
        connection.close()


@router.get("/{dataset_id}/charts", response_model=DatasetChartsResponse)
def get_dataset_charts(
    dataset_id: UUID,
    db: DatabaseSession,
    user: AuthenticatedUser,
) -> DatasetChartsResponse:
    dataset = _get_owned_dataset(db, dataset_id, user)
    parquet_path = Path(dataset.storage_path)
    if not parquet_path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dataset file not found")
    ids = {
        column["name"]
        for column in (dataset.profile or {}).get("columns", [])
        if column.get("semantic_type") == "id"
    }
    histograms, correlation, omitted = build_chart_data(parquet_path, ids)
    return DatasetChartsResponse(
        histograms=histograms, correlation=correlation, omitted_columns=omitted
    )


@router.get("/{dataset_id}/profile", response_model=DatasetProfileResponse)
def get_dataset_profile(
    dataset_id: UUID,
    db: DatabaseSession,
    user: AuthenticatedUser,
) -> DatasetProfileResponse:
    dataset = _get_owned_dataset(db, dataset_id, user)
    profile_data = dataset.profile
    if profile_data is None:
        parquet_path = Path(dataset.storage_path)
        if not parquet_path.exists():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND, detail="Dataset profile not found"
            )
        profile_data = build_profile_with_checks(parquet_path)
        if profile_data is None:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Dataset profile could not be generated",
            )
        dataset.profile = profile_data
        db.commit()
        db.refresh(dataset)

    parsed_profile = DatasetProfile.model_validate(profile_data)
    parsed_checks: DatasetChecks | None = None
    raw_checks = profile_data.get("checks")
    if raw_checks is not None:
        try:
            parsed_checks = DatasetChecks.model_validate(raw_checks)
        except ValidationError:
            logger.warning("Ignoring invalid checks payload on dataset %s", dataset.id)

    return DatasetProfileResponse(
        dataset_id=dataset.id,
        version=parsed_profile.version,
        row_count=parsed_profile.row_count,
        column_count=parsed_profile.column_count,
        columns=parsed_profile.columns,
        checks=parsed_checks,
        descriptions=dict(dataset.column_descriptions or {}),
        metrics=dict(dataset.metrics or {}),
    )


def _dataset_column_items(
    dataset: Dataset, descriptions: Mapping[str, str]
) -> list[DatasetColumnItem]:
    if isinstance(dataset.profile, dict) and isinstance(dataset.profile.get("columns"), list):
        items: list[DatasetColumnItem] = []
        for column in dataset.profile["columns"]:
            if not isinstance(column, dict) or not isinstance(column.get("name"), str):
                continue
            name = column["name"]
            dtype = column.get("dtype") if isinstance(column.get("dtype"), str) else None
            raw_semantic = column.get("semantic_type")
            semantic: SemanticType | None = (
                raw_semantic
                if raw_semantic
                in {"id", "boolean", "datetime", "category", "numeric", "currency", "text", "other"}
                else None
            )
            items.append(
                DatasetColumnItem(
                    name=name,
                    dtype=dtype,
                    semantic_type=semantic,
                    description=descriptions.get(name),
                )
            )
        if items:
            return items

    parquet_path = Path(dataset.storage_path)
    if not parquet_path.exists():
        return []
    connection = duckdb.connect(database=":memory:")
    try:
        described = connection.execute(
            "DESCRIBE SELECT * FROM read_parquet(?)",
            [str(parquet_path.resolve())],
        ).fetchall()
        return [
            DatasetColumnItem(
                name=str(row[0]),
                dtype=str(row[1]),
                semantic_type=None,
                description=descriptions.get(str(row[0])),
            )
            for row in described
        ]
    finally:
        connection.close()


def _build_columns_response(dataset: Dataset) -> DatasetColumnsResponse:
    descriptions = dict(dataset.column_descriptions or {})
    return DatasetColumnsResponse(
        dataset_id=dataset.id,
        columns=_dataset_column_items(dataset, descriptions),
        descriptions=descriptions,
        metrics=dict(dataset.metrics or {}),
        updated_at=dataset.updated_at,
    )


@router.get("/{dataset_id}/columns", response_model=DatasetColumnsResponse)
def get_dataset_columns(
    dataset_id: UUID,
    db: DatabaseSession,
    user: AuthenticatedUser,
) -> DatasetColumnsResponse:
    dataset = _get_owned_dataset(db, dataset_id, user)
    return _build_columns_response(dataset)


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

    return _build_columns_response(dataset)
