import csv
import tempfile
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

import duckdb

from app.data.csv_loader import CsvLoadError, load_csv, normalize_columns


class DatasetConversionError(ValueError):
    """Raised when an uploaded file cannot be converted into a Parquet dataset."""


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


def _csv_to_normalized_csv(source: Path, directory: Path) -> Path:
    table = load_csv(source)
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


def _write_excel_rows(directory: Path, rows: Iterable[Iterable[object]]) -> Path:
    normalized = _new_temp_csv(directory)
    try:
        row_iterator = iter(rows)
        header = next(row_iterator, None)
        if header is None:
            raise DatasetConversionError("Excel workbook contains no rows")
        columns = normalize_columns(["" if value is None else str(value) for value in header])
        with normalized.open("w", encoding="utf-8", newline="") as output:
            writer = csv.writer(output)
            writer.writerow(columns)
            for row in row_iterator:
                values = list(row)
                if len(values) > len(columns):
                    raise DatasetConversionError("Excel row has more fields than its header")
                values.extend([""] * (len(columns) - len(values)))
                writer.writerow(values)
        return normalized
    except Exception:
        normalized.unlink(missing_ok=True)
        raise


def _xlsx_to_csv(source: Path, directory: Path) -> Path:
    from openpyxl import load_workbook

    workbook = load_workbook(source, read_only=True, data_only=True)
    try:
        worksheet = workbook.active
        return _write_excel_rows(directory, worksheet.iter_rows(values_only=True))
    finally:
        workbook.close()


def _xls_to_csv(source: Path, directory: Path) -> Path:
    import xlrd

    workbook = xlrd.open_workbook(source, on_demand=True)
    try:
        if workbook.nsheets == 0:
            raise DatasetConversionError("Excel workbook contains no sheets")
        worksheet = workbook.sheet_by_index(0)

        def rows() -> Iterable[list[object]]:
            for row_index in range(worksheet.nrows):
                values: list[object] = []
                for cell in worksheet.row(row_index):
                    if cell.ctype == xlrd.XL_CELL_DATE:
                        value = xlrd.xldate.xldate_as_datetime(cell.value, workbook.datemode)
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
        if source_format == "csv":
            normalized_source = _csv_to_normalized_csv(source, destination.parent)
            relation_sql = f"read_csv_auto({_sql_path(normalized_source)}, header = true)"
        elif source_format == "xlsx":
            normalized_source = _xlsx_to_csv(source, destination.parent)
            relation_sql = f"read_csv_auto({_sql_path(normalized_source)}, header = true)"
        elif source_format == "xls":
            normalized_source = _xls_to_csv(source, destination.parent)
            relation_sql = f"read_csv_auto({_sql_path(normalized_source)}, header = true)"
        elif source_format == "json":
            relation_sql = f"read_json_auto({_sql_path(source)})"
        elif source_format == "parquet":
            relation_sql = f"read_parquet({_sql_path(source)})"
        else:
            raise DatasetConversionError(f"Unsupported input format: {source_format}")

        connection.execute(f"CREATE TABLE uploaded_dataset AS SELECT * FROM {relation_sql}")
        row_count = int(connection.execute("SELECT COUNT(*) FROM uploaded_dataset").fetchone()[0])
        column_count = len(connection.execute("DESCRIBE uploaded_dataset").fetchall())
        if column_count == 0:
            raise DatasetConversionError("Uploaded dataset contains no columns")
        connection.execute(
            f"COPY uploaded_dataset TO {_sql_path(destination)} (FORMAT PARQUET, COMPRESSION ZSTD)"
        )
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
