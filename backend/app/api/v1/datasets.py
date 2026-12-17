import os
import tempfile
import zipfile
from pathlib import Path
from typing import Annotated
from uuid import uuid4

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from sqlalchemy.orm import Session

from app.api.v1.auth import get_current_user
from app.core.config import get_settings
from app.core.database import get_db
from app.data.dataset_checks import build_profile_with_checks
from app.data.duckdb_store import DatasetConversionError, convert_to_parquet
from app.models import Dataset, User
from app.schemas.dataset import DatasetUploadResponse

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
