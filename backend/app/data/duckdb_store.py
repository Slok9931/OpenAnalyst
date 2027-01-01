import csv
import tempfile
import zipfile
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, time
from pathlib import Path
from typing import TYPE_CHECKING, cast

import duckdb

from app.data.csv_loader import CsvLoadError, load_csv, normalize_columns

if TYPE_CHECKING:
    from openpyxl.worksheet._read_only import ReadOnlyWorksheet

HEADER_PREVIEW_ROWS = 20
# A small compressed file can hold far more than a server can work with.
MAX_ROWS = 50_000_000
MAX_WORKBOOK_BYTES = 1024**3
MEMORY_LIMIT = "512MB"


class DatasetConversionError(ValueError):
    """Raised when an uploaded file cannot be converted into a Parquet dataset."""


class DatasetTooLargeError(DatasetConversionError):
    """The data is too large once unpacked. The message is safe to show."""


@dataclass(frozen=True)
class ParquetDataset:
    path: Path
    row_count: int
    column_count: int


def _sql_path(path: Path) -> str:
    return "'" + str(path.resolve()).replace("'", "''") + "'"


def _new_temp_csv(directory: Path) -> Path:
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", suffix=".csv", dir=directory
    ) as output:
        return Path(output.name)


def _csv_to_normalized_csv(source: Path, directory: Path, *, delimiter: str | None = None) -> Path:
    table = load_csv(source, delimiter=delimiter)
    normalized = _new_temp_csv(directory)
    try:
        with normalized.open("w", encoding="utf-8", newline="") as output:
            writer = csv.writer(output)
            writer.writerow(table.columns)
            for row in table.iter_rows():
                writer.writerow([row[column] for column in table.columns])
        return normalized
    except Exception:
        normalized.unlink(missing_ok=True)
        raise


def _is_empty_cell(value: object) -> bool:
    return value is None or (isinstance(value, str) and not value.strip())


def _cell_text(value: object) -> str:
    return "" if value is None else str(value).strip()


def _looks_like_data_cell(value: object) -> bool:
    if isinstance(value, bool):
        return False
    return isinstance(value, int | float | date | datetime | time)


def _trim_trailing_empty(values: list[object]) -> list[object]:
    end = len(values)
    while end > 0 and _is_empty_cell(values[end - 1]):
        end -= 1
    return values[:end]


def _should_merge_excel_headers(preview_rows: list[list[object]]) -> bool:
    if len(preview_rows) < 3:
        return False
    row0, row1, row2 = preview_rows[0], preview_rows[1], preview_rows[2]
    non_empty_0 = sum(not _is_empty_cell(value) for value in row0)
    non_empty_1 = sum(not _is_empty_cell(value) for value in row1)
    if non_empty_0 < 2 or non_empty_1 <= non_empty_0:
        return False
    if any(_looks_like_data_cell(value) for value in (*row0, *row1)):
        return False
    return any(_looks_like_data_cell(value) for value in row2)


def _extract_excel_header(preview_rows: list[list[object]]) -> tuple[tuple[str, ...], int]:
    max_width = max((len(row) for row in preview_rows), default=0)
    while len(preview_rows) >= 2:
        first = preview_rows[0]
        non_empty = [value for value in first if not _is_empty_cell(value)]
        if (
            max_width >= 2
            and len(non_empty) == 1
            and not _looks_like_data_cell(non_empty[0])
            and any(
                sum(not _is_empty_cell(value) for value in candidate) >= 2
                for candidate in preview_rows[1:5]
            )
        ):
            preview_rows.pop(0)
            continue
        break

    if _should_merge_excel_headers(preview_rows):
        row0, row1 = preview_rows[0], preview_rows[1]
        width = max(len(row0), len(row1))
        combined: list[str] = []
        active_group = ""
        for index in range(width):
            top = _cell_text(row0[index]) if index < len(row0) else ""
            sub = _cell_text(row1[index]) if index < len(row1) else ""
            if top and not sub:
                combined.append(top)
                active_group = ""
            elif top and sub:
                active_group = top
                combined.append(f"{top}_{sub}")
            elif not top and sub:
                combined.append(f"{active_group}_{sub}" if active_group else sub)
            else:
                combined.append("")
                active_group = ""
        return normalize_columns(combined), 2

    header_width = max(len(preview_rows[0]), 1)
    header_cells = [_cell_text(value) for value in preview_rows[0]]
    header_cells.extend([""] * (header_width - len(header_cells)))
    return normalize_columns(header_cells), 1


def _normalize_excel_row(row: list[object], column_count: int) -> list[object]:
    if len(row) > column_count:
        extra = row[column_count:]
        if any(not _is_empty_cell(value) for value in extra):
            raise DatasetConversionError("Excel row has more fields than its header")
        return row[:column_count]
    if len(row) < column_count:
        return [*row, *([""] * (column_count - len(row)))]
    return row


def _write_excel_rows(directory: Path, rows: Iterable[Iterable[object]]) -> Path:
    normalized = _new_temp_csv(directory)
    try:
        row_iterator = iter(rows)
        preview_rows: list[list[object]] = []
        for raw_row in row_iterator:
            trimmed = _trim_trailing_empty(list(raw_row))
            if not trimmed:
                continue
            preview_rows.append(trimmed)
            if len(preview_rows) >= HEADER_PREVIEW_ROWS:
                break

        if not preview_rows:
            raise DatasetConversionError("Excel workbook contains no rows")

        columns, data_start = _extract_excel_header(preview_rows)
        column_count = len(columns)

        with normalized.open("w", encoding="utf-8", newline="") as output:
            writer = csv.writer(output)
            writer.writerow(columns)
            for row in preview_rows[data_start:]:
                writer.writerow(_normalize_excel_row(row, column_count))
            for raw_row in row_iterator:
                values = _trim_trailing_empty(list(raw_row))
                if not values:
                    continue
                writer.writerow(_normalize_excel_row(values, column_count))
        return normalized
    except Exception:
        normalized.unlink(missing_ok=True)
        raise


def _xlsx_to_csv(source: Path, directory: Path) -> Path:
    from openpyxl import load_workbook

    with zipfile.ZipFile(source) as archive:
        if sum(item.file_size for item in archive.infolist()) > MAX_WORKBOOK_BYTES:
            raise DatasetTooLargeError("The workbook is too large once unpacked")
    workbook = load_workbook(source, read_only=True, data_only=True)
    try:
        # A workbook loaded read-only exposes a read-only worksheet for tabular
        # input. Leave invalid active-sheet errors to the existing conversion path.
        worksheet = cast("ReadOnlyWorksheet", workbook.active)
        return _write_excel_rows(directory, worksheet.iter_rows(values_only=True))
    finally:
        workbook.close()


def _xls_to_csv(source: Path, directory: Path) -> Path:
    import xlrd

    workbook = xlrd.open_workbook(str(source), on_demand=True)
    try:
        if workbook.nsheets == 0:
            raise DatasetConversionError("Excel workbook contains no sheets")
        worksheet = workbook.sheet_by_index(0)

        def rows() -> Iterable[list[object]]:
            for row_index in range(worksheet.nrows):
                values: list[object] = []
                for cell in worksheet.row(row_index):
                    if cell.ctype == xlrd.XL_CELL_DATE:
                        # xlrd date cells contain numeric Excel serial dates.
                        value = xlrd.xldate.xldate_as_datetime(
                            cast(int | float, cell.value), workbook.datemode
                        )
                        values.append(value.isoformat())
                    else:
                        values.append(cell.value)
                yield values

        return _write_excel_rows(directory, rows())
    finally:
        workbook.release_resources()


def convert_to_parquet(source: Path, source_format: str, destination: Path) -> ParquetDataset:
    """Convert a source file into a typed Parquet artifact with DuckDB."""
    source = source.resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    normalized_source: Path | None = None
    connection = duckdb.connect(database=":memory:")
    try:
        if source_format in ("csv", "tsv"):
            normalized_source = _csv_to_normalized_csv(
                source, destination.parent, delimiter="\t" if source_format == "tsv" else None
            )
            relation_sql = f"read_csv_auto({_sql_path(normalized_source)}, header = true)"
        elif source_format == "xlsx":
            normalized_source = _xlsx_to_csv(source, destination.parent)
            relation_sql = f"read_csv_auto({_sql_path(normalized_source)}, header = true)"
        elif source_format == "xls":
            normalized_source = _xls_to_csv(source, destination.parent)
            relation_sql = f"read_csv_auto({_sql_path(normalized_source)}, header = true)"
        elif source_format in ("json", "jsonl", "ndjson"):
            relation_sql = f"read_json_auto({_sql_path(source)})"
        elif source_format == "parquet":
            relation_sql = f"read_parquet({_sql_path(source)})"
        else:
            raise DatasetConversionError(f"Unsupported input format: {source_format}")

        # Straight to the file, so that memory does not grow with the data.
        connection.execute(f"SET memory_limit = '{MEMORY_LIMIT}'")
        connection.execute(f"SET temp_directory = {_sql_path(destination.parent / '.duckdb')}")
        connection.execute(
            f"COPY (SELECT * FROM {relation_sql} LIMIT {MAX_ROWS + 1}) "
            f"TO {_sql_path(destination)} (FORMAT PARQUET, COMPRESSION ZSTD)"
        )
        written = f"read_parquet({_sql_path(destination)})"
        count_row = connection.execute(f"SELECT COUNT(*) FROM {written}").fetchone()
        row_count = int(count_row[0]) if count_row is not None else 0
        if row_count > MAX_ROWS:
            raise DatasetTooLargeError(f"A dataset can have at most {MAX_ROWS:,} rows")
        column_count = len(connection.execute(f"DESCRIBE SELECT * FROM {written}").fetchall())
        if column_count == 0:
            raise DatasetConversionError("Uploaded dataset contains no columns")
        return ParquetDataset(destination, row_count, column_count)
    except (CsvLoadError, DatasetConversionError):
        destination.unlink(missing_ok=True)
        raise
    except Exception as error:
        destination.unlink(missing_ok=True)
        raise DatasetConversionError("Uploaded file could not be converted to Parquet") from error
    finally:
        connection.close()
        if normalized_source is not None:
            normalized_source.unlink(missing_ok=True)
