"""Per-column profiling for datasets stored as Parquet.

The profiler reads the Parquet artifact with DuckDB, so every statistic is computed by SQL over
the full column and never by a model. Results are plain JSON-compatible data that can be stored in
``Dataset.profile`` and later used to build prompt context.
"""

import logging
import math
import re
from decimal import Decimal
from pathlib import Path
from typing import Any

import duckdb

from app.schemas.profile import ColumnProfile, DatasetProfile, JsonScalar, SemanticType, TopValue

logger = logging.getLogger(__name__)

PROFILE_VERSION = 1
TOP_VALUE_LIMIT = 20
SAMPLE_VALUE_LIMIT = 5

SEMANTIC_SAMPLE_SIZE = 1000

EXACT_DISTINCT_ROW_LIMIT = 1_000_000
MAX_VALUE_LENGTH = 100

TEXT_AVG_LENGTH = 40

MIN_ROWS_FOR_UNIQUE_ID = 20

PATTERN_MATCH_SHARE = 0.9
QUANTILES = (0.25, 0.5, 0.75)

_INTEGER_TYPES = frozenset(
    {
        "TINYINT",
        "SMALLINT",
        "INTEGER",
        "BIGINT",
        "HUGEINT",
        "UTINYINT",
        "USMALLINT",
        "UINTEGER",
        "UBIGINT",
        "UHUGEINT",
    }
)
_FLOAT_TYPES = frozenset({"FLOAT", "DOUBLE"})
_TEMPORAL_TYPES = frozenset(
    {
        "DATE",
        "TIME",
        "TIME WITH TIME ZONE",
        "TIMESTAMP",
        "TIMESTAMP_S",
        "TIMESTAMP_MS",
        "TIMESTAMP_NS",
        "TIMESTAMP WITH TIME ZONE",
    }
)

_ID_NAME_TOKENS = frozenset({"id", "uuid", "guid"})
_CURRENCY_NAME_TOKENS = frozenset(
    {
        "amount",
        "balance",
        "charge",
        "cost",
        "fare",
        "fee",
        "income",
        "pay",
        "payment",
        "price",
        "profit",
        "revenue",
        "salary",
        "spend",
        "spending",
        "wage",
    }
)
_BOOLEAN_WORDS = frozenset({"true", "false", "yes", "no", "y", "n", "t", "f", "0", "1"})

_CURRENCY_CODES = r"(?:USD|EUR|GBP|INR|JPY|CAD|AUD|CHF|CNY)"
_CURRENCY_VALUE = re.compile(
    r"^[-+(]?\s*[$€£¥₹]\s*[-+]?\d[\d,]*(?:\.\d+)?\s*\)?$"
    rf"|^[-+]?\d[\d,]*(?:\.\d+)?\s*{_CURRENCY_CODES}$"
    rf"|^{_CURRENCY_CODES}\s*[-+]?\d[\d,]*(?:\.\d+)?$"
)
_DATE_VALUE = re.compile(
    r"^\d{4}[-/.]\d{1,2}[-/.]\d{1,2}(?:[T ]\d{1,2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?$"
    r"|^\d{1,2}[-/.]\d{1,2}[-/.]\d{2,4}(?:\s+\d{1,2}:\d{2}(?::\d{2})?)?$"
    r"|^\d{1,2}\s+[A-Za-z]{3,9}\.?,?\s+\d{4}$"
    r"|^[A-Za-z]{3,9}\.?\s+\d{1,2},?\s+\d{4}$"
)


def _quote_identifier(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _sql_literal(path: Path) -> str:
    return "'" + str(path.resolve()).replace("'", "''") + "'"


def _type_family(dtype: str) -> str:
    upper = dtype.upper()
    if upper in _INTEGER_TYPES:
        return "integer"
    if upper in _FLOAT_TYPES:
        return "float"
    if upper.startswith("DECIMAL"):
        return "decimal"
    if upper == "VARCHAR":
        return "string"
    if upper == "BOOLEAN":
        return "boolean"
    if upper in _TEMPORAL_TYPES:
        return "temporal"
    return "other"


def _name_tokens(name: str) -> list[str]:
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name)
    return [token.lower() for token in re.split(r"[^A-Za-z0-9]+", spaced) if token]


def _looks_like_id_name(name: str) -> bool:
    return not _ID_NAME_TOKENS.isdisjoint(_name_tokens(name))


def _looks_like_currency_name(name: str) -> bool:
    return not _CURRENCY_NAME_TOKENS.isdisjoint(_name_tokens(name))


def _truncate(value: str) -> str:
    if len(value) <= MAX_VALUE_LENGTH:
        return value
    return value[:MAX_VALUE_LENGTH] + "…"


def _json_value(value: object) -> JsonScalar:
    """Convert a DuckDB result value into a JSON-compatible scalar."""
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float | Decimal):
        number = float(value)
        return number if math.isfinite(number) else None
    if isinstance(value, str):
        return _truncate(value)
    return _truncate(str(value))


def _extreme(value: object) -> int | float | str | None:
    converted = _json_value(value)
    if isinstance(converted, bool):
        return None
    return converted


def _rounded(value: object) -> float | None:
    converted = _json_value(value)
    if isinstance(converted, bool) or not isinstance(converted, int | float):
        return None
    return round(float(converted), 6)


def _fetch_one(connection: duckdb.DuckDBPyConnection, sql: str) -> tuple[Any, ...]:
    row = connection.execute(sql).fetchone()
    if row is None:
        raise RuntimeError("Profiling query returned no rows")
    return row


def _share_matching(values: list[str], pattern: re.Pattern[str]) -> float:
    if not values:
        return 0.0
    matches = sum(1 for value in values if pattern.match(value.strip()))
    return matches / len(values)


def _is_effectively_unique(distinct: int, non_null: int, approximate: bool) -> bool:
    if approximate:
        return distinct >= non_null * 0.95
    return distinct == non_null


def _infer_semantic_type(
    name: str,
    dtype: str,
    family: str,
    profile: ColumnProfile,
    string_sample: list[str],
) -> SemanticType:
    if dtype.upper() == "UUID":
        return "id"
    if family == "boolean":
        return "boolean"
    if family == "temporal":
        return "datetime"

    distinct = profile.distinct_count
    non_null = profile.non_null_count

    if family == "integer":
        if (
            distinct is not None
            and distinct <= 2
            and isinstance(profile.min, int)
            and isinstance(profile.max, int)
            and profile.min >= 0
            and profile.max <= 1
        ):
            return "boolean"
        if _looks_like_id_name(name):
            return "id"

        if (
            distinct is not None
            and not profile.distinct_is_approximate
            and non_null >= MIN_ROWS_FOR_UNIQUE_ID
            and distinct == non_null
            and isinstance(profile.min, int)
            and isinstance(profile.max, int)
            and profile.min in (0, 1)
            and profile.max - profile.min + 1 == non_null
        ):
            return "id"
        return "currency" if _looks_like_currency_name(name) else "numeric"

    if family in {"float", "decimal"}:
        return "currency" if _looks_like_currency_name(name) else "numeric"

    if family == "string":
        if non_null == 0:
            return "other"
        lowered = {value.strip().lower() for value in string_sample}
        if distinct is not None and distinct <= 2 and lowered <= _BOOLEAN_WORDS:
            return "boolean"
        if _looks_like_id_name(name):
            return "id"
        if _share_matching(string_sample, _DATE_VALUE) >= PATTERN_MATCH_SHARE:
            return "datetime"
        if _share_matching(string_sample, _CURRENCY_VALUE) >= PATTERN_MATCH_SHARE:
            return "currency"
        if profile.avg_length is not None and profile.avg_length >= TEXT_AVG_LENGTH:
            return "text"
        has_whitespace = any(re.search(r"\s", value) for value in string_sample)
        if (
            distinct is not None
            and non_null >= MIN_ROWS_FOR_UNIQUE_ID
            and _is_effectively_unique(distinct, non_null, profile.distinct_is_approximate)
            and not has_whitespace
        ):
            return "id"
        return "category"

    return "other"


def _profile_column(
    connection: duckdb.DuckDBPyConnection,
    position: int,
    name: str,
    dtype: str,
    row_count: int,
) -> ColumnProfile:
    family = _type_family(dtype)
    column = _quote_identifier(name)
    if family in {"integer", "float", "decimal", "string", "boolean"}:
        value_expr = column
    else:
        value_expr = f"CAST({column} AS VARCHAR)"

    approximate = row_count > EXACT_DISTINCT_ROW_LIMIT
    if approximate:
        distinct_sql = f"approx_count_distinct({value_expr})"
    else:
        distinct_sql = f"COUNT(DISTINCT {value_expr})"
    non_null, distinct = _fetch_one(
        connection, f"SELECT COUNT({column}), {distinct_sql} FROM profiled"
    )
    non_null = int(non_null)
    null_count = row_count - non_null

    profile = ColumnProfile(
        name=name,
        position=position,
        dtype=dtype,
        semantic_type="other",
        non_null_count=non_null,
        null_count=null_count,
        null_pct=round(null_count / row_count * 100, 2) if row_count else 0.0,
        distinct_count=int(distinct),
        distinct_is_approximate=approximate,
    )

    if family in {"integer", "float", "decimal"}:
        if family == "float":
            measure = f"CASE WHEN isfinite({column}) THEN CAST({column} AS DOUBLE) END"
        else:
            measure = f"CAST({column} AS DOUBLE)"
        extreme = column if family == "integer" else measure
        quantile_list = ", ".join(str(q) for q in QUANTILES)
        low, high, mean, std, quantiles = _fetch_one(
            connection,
            f"SELECT MIN({extreme}), MAX({extreme}), AVG({measure}), STDDEV_SAMP({measure}), "
            f"quantile_cont({measure}, [{quantile_list}]) FROM profiled",
        )
        profile.min = _extreme(low)
        profile.max = _extreme(high)
        profile.mean = _rounded(mean)
        profile.std = _rounded(std)
        if quantiles:
            profile.q25, profile.median, profile.q75 = (_rounded(q) for q in quantiles)
    elif family == "temporal":
        low, high = _fetch_one(
            connection,
            f"SELECT CAST(MIN({column}) AS VARCHAR), CAST(MAX({column}) AS VARCHAR) "
            "FROM profiled",
        )
        profile.min = _extreme(low)
        profile.max = _extreme(high)
    elif family == "string":
        shortest, longest, average = _fetch_one(
            connection,
            f"SELECT MIN(length({column})), MAX(length({column})), AVG(length({column})) "
            "FROM profiled",
        )
        profile.min_length = None if shortest is None else int(shortest)
        profile.max_length = None if longest is None else int(longest)
        profile.avg_length = _rounded(average)

    if non_null > 0 and not _is_effectively_unique(
        profile.distinct_count or 0, non_null, approximate
    ):
        rows = connection.execute(
            f"SELECT {value_expr}, COUNT(*) FROM profiled WHERE {column} IS NOT NULL "
            f"GROUP BY 1 ORDER BY 2 DESC, 1 ASC LIMIT {TOP_VALUE_LIMIT}"
        ).fetchall()
        profile.top_values = [
            TopValue(
                value=_json_value(value), count=int(count), pct=round(count / non_null * 100, 2)
            )
            for value, count in rows
        ]

    sample_rows = connection.execute(
        f"SELECT {value_expr} FROM profiled WHERE {column} IS NOT NULL "
        f"LIMIT {SEMANTIC_SAMPLE_SIZE}"
    ).fetchall()
    samples = [row[0] for row in sample_rows]
    distinct_samples: list[JsonScalar] = []
    seen: set[object] = set()
    for sample in samples:
        key = sample if isinstance(sample, str | int | bool) else str(sample)
        if key in seen:
            continue
        seen.add(key)
        distinct_samples.append(_json_value(sample))
        if len(distinct_samples) == SAMPLE_VALUE_LIMIT:
            break
    profile.sample_values = distinct_samples

    string_sample = [sample for sample in samples if isinstance(sample, str)]
    profile.semantic_type = _infer_semantic_type(name, dtype, family, profile, string_sample)
    return profile


def profile_parquet(path: Path) -> DatasetProfile:
    """Profile every column of a Parquet file."""
    connection = duckdb.connect(database=":memory:")
    try:
        connection.execute(
            f"CREATE VIEW profiled AS SELECT * FROM read_parquet({_sql_literal(path)})"
        )
        described = connection.execute("DESCRIBE profiled").fetchall()
        row_count = int(_fetch_one(connection, "SELECT COUNT(*) FROM profiled")[0])
        columns = [
            _profile_column(connection, position, str(row[0]), str(row[1]), row_count)
            for position, row in enumerate(described)
        ]
        return DatasetProfile(
            version=PROFILE_VERSION,
            row_count=row_count,
            column_count=len(columns),
            columns=columns,
        )
    finally:
        connection.close()


def profile_parquet_safely(path: Path) -> dict[str, Any] | None:
    """Return a JSON-ready profile, or ``None`` if profiling fails.

    A profiling failure must not discard an upload that was otherwise converted successfully.
    """
    try:
        return profile_parquet(path).model_dump(mode="json")
    except Exception:
        logger.exception("Dataset profiling failed")
        return None
