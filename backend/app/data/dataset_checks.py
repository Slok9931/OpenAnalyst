import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any, TypeVar

import duckdb

from app.data.profiler import profile_parquet_safely
from app.schemas.dataset_checks import (
    ConstantColumn,
    DatasetChecks,
    HighCardinalityColumn,
    MixedTypeColumn,
    OutlierColumn,
)
from app.schemas.profile import ColumnProfile, DatasetProfile

logger = logging.getLogger(__name__)

T = TypeVar("T")

CHECKS_VERSION = 1
HIGH_CARDINALITY_THRESHOLD = 50
OUTLIER_IQR_MULTIPLIER = 1.5
OUTLIER_MIN_ROWS = 10
MIXED_TYPE_MIN_NUMERIC_PCT = 5.0
MIXED_TYPE_EXAMPLE_LIMIT = 5
MIXED_TYPE_EXAMPLE_SCAN = 500
MAX_EXAMPLE_LENGTH = 100
NUMERIC_STRING_PATTERN = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"
FLOAT_TYPES = frozenset({"FLOAT", "DOUBLE"})


def _quote_identifier(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _sql_literal(path: Path) -> str:
    return "'" + str(path.resolve()).replace("'", "''") + "'"


def _fetch_one(connection: duckdb.DuckDBPyConnection, sql: str) -> tuple[Any, ...]:
    row = connection.execute(sql).fetchone()
    if row is None:
        raise RuntimeError("Check query returned no rows")
    return row


def _attempt(label: str, action: Callable[[], T]) -> T | None:
    try:
        return action()
    except Exception:
        logger.exception("Dataset check failed: %s", label)
        return None


def _percent(part: int, whole: int) -> float:
    if whole <= 0 or part <= 0:
        return 0.0
    value = round(part / whole * 100, 2)
    if part < whole:
        return min(99.99, max(0.01, value))
    return value


def _duplicate_rows(connection: duckdb.DuckDBPyConnection, row_count: int) -> tuple[int, float]:
    if row_count == 0:
        return 0, 0.0
    distinct_rows = int(
        _fetch_one(connection, "SELECT COUNT(*) FROM (SELECT DISTINCT * FROM profiled)")[0]
    )
    duplicates = row_count - distinct_rows
    return duplicates, _percent(duplicates, row_count)


def _empty_columns(profile: DatasetProfile) -> list[str]:
    if profile.row_count == 0:
        return []
    return [column.name for column in profile.columns if column.non_null_count == 0]


def _constant_columns(profile: DatasetProfile) -> list[ConstantColumn]:
    if profile.row_count < 2:
        return []
    return [
        ConstantColumn(
            name=column.name,
            value=column.sample_values[0] if column.sample_values else None,
        )
        for column in profile.columns
        if column.non_null_count > 0 and column.distinct_count == 1
    ]


def _high_cardinality_columns(profile: DatasetProfile) -> list[HighCardinalityColumn]:
    return [
        HighCardinalityColumn(
            name=column.name,
            distinct_count=column.distinct_count,
            distinct_pct=min(100.0, _percent(column.distinct_count, column.non_null_count)),
        )
        for column in profile.columns
        if column.semantic_type == "category"
        and column.distinct_count is not None
        and column.distinct_count > HIGH_CARDINALITY_THRESHOLD
    ]


def _measure_expression(column: ColumnProfile) -> str:
    quoted = _quote_identifier(column.name)
    if column.dtype.upper() in FLOAT_TYPES:
        return f"CASE WHEN isfinite({quoted}) THEN CAST({quoted} AS DOUBLE) END"
    return f"CAST({quoted} AS DOUBLE)"


def _outlier_columns(
    connection: duckdb.DuckDBPyConnection, profile: DatasetProfile
) -> list[OutlierColumn]:
    candidates: list[tuple[ColumnProfile, float, float]] = []
    for column in profile.columns:
        if (
            column.semantic_type in {"numeric", "currency"}
            and column.non_null_count >= OUTLIER_MIN_ROWS
            and column.mean is not None
            and column.q25 is not None
            and column.q75 is not None
        ):
            spread = column.q75 - column.q25
            if spread > 0:
                lower = column.q25 - OUTLIER_IQR_MULTIPLIER * spread
                upper = column.q75 + OUTLIER_IQR_MULTIPLIER * spread
                candidates.append((column, lower, upper))
    if not candidates:
        return []

    selects: list[str] = []
    for column, lower, upper in candidates:
        measure = _measure_expression(column)
        selects.append(f"COUNT(*) FILTER (WHERE {measure} < {lower!r})")
        selects.append(f"COUNT(*) FILTER (WHERE {measure} > {upper!r})")
    counts = _fetch_one(connection, "SELECT " + ", ".join(selects) + " FROM profiled")

    results: list[OutlierColumn] = []
    for index, (column, lower, upper) in enumerate(candidates):
        low_count = int(counts[index * 2])
        high_count = int(counts[index * 2 + 1])
        if low_count + high_count == 0:
            continue
        results.append(
            OutlierColumn(
                name=column.name,
                lower_fence=round(lower, 6),
                upper_fence=round(upper, 6),
                low_count=low_count,
                high_count=high_count,
                outlier_count=low_count + high_count,
                outlier_pct=_percent(low_count + high_count, column.non_null_count),
            )
        )
    return results


def _numeric_match(quoted_column: str) -> str:
    return f"regexp_full_match(trim({quoted_column}), '{NUMERIC_STRING_PATTERN}')"


def _mixed_type_examples(
    connection: duckdb.DuckDBPyConnection, column: ColumnProfile, minority_is_numeric: bool
) -> list[str]:
    quoted = _quote_identifier(column.name)
    negation = "" if minority_is_numeric else "NOT "
    rows = connection.execute(
        f"SELECT {quoted} FROM profiled WHERE {quoted} IS NOT NULL "
        f"AND {negation}{_numeric_match(quoted)} LIMIT {MIXED_TYPE_EXAMPLE_SCAN}"
    ).fetchall()
    examples: list[str] = []
    for (value,) in rows:
        text = str(value)
        if len(text) > MAX_EXAMPLE_LENGTH:
            text = text[:MAX_EXAMPLE_LENGTH] + "…"
        if text not in examples:
            examples.append(text)
        if len(examples) == MIXED_TYPE_EXAMPLE_LIMIT:
            break
    return examples


def _mixed_type_columns(
    connection: duckdb.DuckDBPyConnection, profile: DatasetProfile
) -> list[MixedTypeColumn]:
    candidates = [
        column
        for column in profile.columns
        if column.dtype.upper() == "VARCHAR"
        and column.semantic_type not in {"boolean", "datetime"}
        and column.non_null_count > 0
    ]
    if not candidates:
        return []

    selects = [
        f"COUNT(*) FILTER (WHERE {_numeric_match(_quote_identifier(column.name))})"
        for column in candidates
    ]
    counts = _fetch_one(connection, "SELECT " + ", ".join(selects) + " FROM profiled")

    results: list[MixedTypeColumn] = []
    for column, raw_count in zip(candidates, counts, strict=True):
        numeric_count = int(raw_count)
        non_numeric_count = column.non_null_count - numeric_count
        numeric_pct = _percent(numeric_count, column.non_null_count)
        if numeric_count == 0 or non_numeric_count == 0:
            continue
        if numeric_pct < MIXED_TYPE_MIN_NUMERIC_PCT:
            continue
        results.append(
            MixedTypeColumn(
                name=column.name,
                numeric_count=numeric_count,
                non_numeric_count=non_numeric_count,
                numeric_pct=numeric_pct,
                examples=_mixed_type_examples(connection, column, numeric_pct < 50),
            )
        )
    return results


def run_dataset_checks(path: Path, profile: DatasetProfile) -> DatasetChecks:
    connection = duckdb.connect(database=":memory:")
    try:
        connection.execute(
            f"CREATE VIEW profiled AS SELECT * FROM read_parquet({_sql_literal(path)})"
        )
        duplicates = _attempt(
            "duplicate rows", lambda: _duplicate_rows(connection, profile.row_count)
        )
        empty = _attempt("empty columns", lambda: _empty_columns(profile))
        constant = _attempt("constant columns", lambda: _constant_columns(profile))
        high_cardinality = _attempt(
            "high-cardinality columns", lambda: _high_cardinality_columns(profile)
        )
        outliers = _attempt("outliers", lambda: _outlier_columns(connection, profile))
        mixed = _attempt("mixed types", lambda: _mixed_type_columns(connection, profile))
        return DatasetChecks(
            version=CHECKS_VERSION,
            row_count=profile.row_count,
            column_count=profile.column_count,
            duplicate_row_count=duplicates[0] if duplicates else None,
            duplicate_row_pct=duplicates[1] if duplicates else None,
            empty_columns=empty or [],
            constant_columns=constant or [],
            high_cardinality_columns=high_cardinality or [],
            outlier_columns=outliers or [],
            mixed_type_columns=mixed or [],
        )
    finally:
        connection.close()


def build_profile_with_checks(path: Path) -> dict[str, Any] | None:
    profile_data = profile_parquet_safely(path)
    if profile_data is None:
        return None
    try:
        profile = DatasetProfile.model_validate(profile_data)
        checks = run_dataset_checks(path, profile)
        profile_data["checks"] = checks.model_dump(mode="json")
    except Exception:
        logger.exception("Dataset checks failed")
    return profile_data
