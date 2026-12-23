"""Compact, prompt-safe schema summary builder for LLM text-to-SQL and analysis prompts.

The builder turns a :class:`DatasetProfile` (and optional :class:`DatasetChecks`, user column
descriptions, and metric definitions) into a compact :class:`SchemaSummary` as well as formatted
text and JSON strings. Wide tables are truncated by prioritizing informative and query-relevant
columns after progressively reducing per-column detail, while strictly respecting ``max_chars``
and ``max_columns`` budgets.
"""

import json
import logging
import math
import re
from collections.abc import Mapping, Sequence
from typing import Any, Literal

from pydantic import ValidationError

from app.schemas.dataset_checks import DatasetChecks, MixedTypeColumn, OutlierColumn
from app.schemas.profile import ColumnProfile, DatasetProfile, JsonScalar, SemanticType
from app.schemas.schema_summary import ColumnSummary, SchemaSummary, SummaryDetailLevel

logger = logging.getLogger(__name__)

SUMMARY_VERSION = 1
DEFAULT_MAX_CHARS = 4000
DEFAULT_MAX_COLUMNS = 50
MAX_ENUM_VALUES = 20
WIDE_TABLE_COLUMNS = 30
MAX_SAMPLE_VALUES = 3
MAX_VALUE_CHARS = 40
MAX_DESCRIPTION_CHARS = 120
MAX_METRIC_CHARS = 160
MAX_OMITTED_NAMES = 20

_STOP_WORDS = frozenset(
    [
        "a",
        "an",
        "and",
        "are",
        "as",
        "at",
        "be",
        "by",
        "did",
        "do",
        "each",
        "for",
        "from",
        "had",
        "has",
        "have",
        "how",
        "in",
        "is",
        "it",
        "its",
        "many",
        "me",
        "much",
        "of",
        "on",
        "or",
        "per",
        "show",
        "that",
        "the",
        "their",
        "there",
        "these",
        "this",
        "to",
        "was",
        "were",
        "what",
        "when",
        "where",
        "which",
        "who",
        "with",
    ]
)

OutputFormat = Literal["text", "json"]

_DETAIL_LEVELS: tuple[SummaryDetailLevel, ...] = ("full", "compact", "minimal")
_CONTROL_CHARS = re.compile(r"[\x00-\x1f\x7f]+")
_WHITESPACE = re.compile(r"\s+")

_SEMANTIC_WEIGHTS: dict[SemanticType, int] = {
    "datetime": 60,
    "currency": 55,
    "numeric": 50,
    "category": 45,
    "boolean": 40,
    "id": 35,
    "text": 15,
    "other": 10,
}


def _name_tokens(name: str) -> list[str]:
    spaced = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", name)
    return [token.lower() for token in re.split(r"[^A-Za-z0-9]+", spaced) if token]


def _stem(token: str) -> str:
    """Drop a plural ending, so that "regions" matches "region"."""
    if len(token) > 4 and token.endswith("ies"):
        return f"{token[:-3]}y"
    if len(token) > 3 and token.endswith("s") and not token.endswith("ss"):
        return token[:-1]
    return token


def _stems(text: str) -> set[str]:
    return {_stem(token) for token in _name_tokens(text) if len(token) >= 2}


def question_terms(question: str) -> set[str]:
    """The words of a question that say what it is about."""
    return _stems(question) - _STOP_WORDS


def _sanitize_text(value: str, max_length: int) -> str:
    """Collapse control characters and newlines so cell values cannot inject prompt structure."""
    cleaned = _CONTROL_CHARS.sub(" ", value)
    collapsed = _WHITESPACE.sub(" ", cleaned).strip()
    if max_length <= 0:
        return ""
    if len(collapsed) <= max_length:
        return collapsed
    if max_length == 1:
        return collapsed[:1]
    trimmed = collapsed[: max_length - 1].rstrip()
    return f"{trimmed}…"


def _sanitize_scalar(value: JsonScalar, max_length: int = MAX_VALUE_CHARS) -> JsonScalar:
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            return None
        return round(value, 4)
    return _sanitize_text(str(value), max_length)


def _format_number(value: float) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int):
        return str(value)
    if not math.isfinite(value):
        return "null"
    abs_value = abs(value)
    if abs_value >= 1e9 or (0 < abs_value < 1e-4):
        return f"{value:.3g}"
    formatted = f"{value:.4f}".rstrip("0").rstrip(".")
    return "0" if formatted == "-0" else formatted


def _format_scalar(value: JsonScalar) -> str:
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, int | float):
        return _format_number(value)
    return json.dumps(_sanitize_text(str(value), MAX_VALUE_CHARS), ensure_ascii=False)


def _coerce_inputs(
    profile: DatasetProfile | Mapping[str, Any],
    checks: DatasetChecks | Mapping[str, Any] | None,
) -> tuple[DatasetProfile, DatasetChecks | None]:
    if isinstance(profile, DatasetProfile):
        parsed_profile = profile
        raw_checks = None
    else:
        parsed_profile = DatasetProfile.model_validate(profile)
        raw_checks = profile.get("checks")

    parsed_checks: DatasetChecks | None = None
    if checks is not None:
        parsed_checks = (
            checks if isinstance(checks, DatasetChecks) else DatasetChecks.model_validate(checks)
        )
    elif raw_checks is not None:
        try:
            parsed_checks = DatasetChecks.model_validate(raw_checks)
        except ValidationError:
            logger.warning("Ignoring invalid checks payload while building schema summary")
    return parsed_profile, parsed_checks


class _ChecksIndex:
    def __init__(self, checks: DatasetChecks | None) -> None:
        if checks is None:
            self.empty: set[str] = set()
            self.constant: set[str] = set()
            self.high_cardinality: set[str] = set()
            self.outliers: dict[str, OutlierColumn] = {}
            self.mixed_types: dict[str, MixedTypeColumn] = {}
            return
        self.empty = set(checks.empty_columns)
        self.constant = {item.name for item in checks.constant_columns}
        self.high_cardinality = {item.name for item in checks.high_cardinality_columns}
        self.outliers = {item.name: item for item in checks.outlier_columns}
        self.mixed_types = {item.name: item for item in checks.mixed_type_columns}


def _column_warnings(
    column: ColumnProfile,
    row_count: int,
    index: _ChecksIndex,
) -> list[str]:
    warnings: list[str] = []
    if column.name in index.empty or (row_count > 0 and column.non_null_count == 0):
        warnings.append("empty")
    elif column.name in index.constant or (
        row_count >= 2 and column.non_null_count > 0 and column.distinct_count == 1
    ):
        warnings.append("constant")

    if column.name in index.high_cardinality:
        warnings.append("high_cardinality")

    outlier = index.outliers.get(column.name)
    if outlier is not None:
        warnings.append(f"outliers({outlier.outlier_count})")

    mixed = index.mixed_types.get(column.name)
    if mixed is not None:
        if mixed.examples:
            example = json.dumps(_sanitize_text(mixed.examples[0], 20), ensure_ascii=False)
            warnings.append(f"mixed_type({mixed.numeric_pct}% numeric, e.g. {example})")
        else:
            warnings.append(f"mixed_type({mixed.numeric_pct}% numeric)")

    return warnings


def _extract_enum_values(column: ColumnProfile) -> list[JsonScalar] | None:
    if column.semantic_type not in {"category", "boolean"}:
        return None
    if column.distinct_count is None or not (0 < column.distinct_count <= MAX_ENUM_VALUES):
        return None
    if column.top_values and len(column.top_values) >= column.distinct_count:
        return [_sanitize_scalar(item.value) for item in column.top_values[:MAX_ENUM_VALUES]]
    if column.semantic_type == "boolean" and column.sample_values:
        return [_sanitize_scalar(value) for value in column.sample_values[:MAX_ENUM_VALUES]]
    return None


def _extract_sample_values(
    column: ColumnProfile,
    has_enums: bool,
) -> list[JsonScalar] | None:
    if has_enums:
        return None
    if (
        column.semantic_type in {"numeric", "currency"}
        and column.min is not None
        and column.max is not None
    ):
        return None
    if (
        column.semantic_type == "datetime"
        and column.dtype.upper() != "VARCHAR"
        and column.min is not None
        and column.max is not None
    ):
        return None

    source: list[JsonScalar]
    if column.semantic_type == "category" and column.top_values:
        source = [item.value for item in column.top_values[:MAX_SAMPLE_VALUES]]
    else:
        source = column.sample_values[:MAX_SAMPLE_VALUES]
    cleaned = [_sanitize_scalar(value) for value in source if value is not None]
    return cleaned or None


def _build_column_summary(
    column: ColumnProfile,
    row_count: int,
    detail_level: SummaryDetailLevel,
    index: _ChecksIndex,
    descriptions: Mapping[str, str],
) -> ColumnSummary:
    if detail_level == "minimal":
        return ColumnSummary(
            name=column.name,
            dtype=column.dtype,
            semantic_type=column.semantic_type,
        )

    description = descriptions.get(column.name)
    sanitized_description = (
        _sanitize_text(description, MAX_DESCRIPTION_CHARS) if description else None
    )
    enum_values = _extract_enum_values(column)
    warnings = _column_warnings(column, row_count, index)

    summary = ColumnSummary(
        name=column.name,
        dtype=column.dtype,
        semantic_type=column.semantic_type,
        description=sanitized_description or None,
        null_pct=column.null_pct if column.null_pct > 0 else None,
        distinct_count=column.distinct_count,
        distinct_is_approximate=True if column.distinct_is_approximate else None,
        warnings=warnings or None,
    )

    if column.semantic_type in {"numeric", "currency"}:
        summary.min = _sanitize_scalar(column.min) if column.min is not None else None
        summary.max = _sanitize_scalar(column.max) if column.max is not None else None
        if column.mean is not None and math.isfinite(column.mean):
            summary.mean = round(column.mean, 4)
    elif column.semantic_type == "datetime":
        summary.min = _sanitize_scalar(column.min) if column.min is not None else None
        summary.max = _sanitize_scalar(column.max) if column.max is not None else None

    summary.enum_values = enum_values
    if detail_level == "full":
        summary.sample_values = _extract_sample_values(column, enum_values is not None)
    return summary


def _rank_columns(
    columns: Sequence[ColumnProfile],
    row_count: int,
    index: _ChecksIndex,
    descriptions: Mapping[str, str],
    focus_columns: Sequence[str] | None,
    question: str | None,
) -> list[ColumnProfile]:
    focus_exact = set(focus_columns or ())
    focus_lower = {name.lower() for name in focus_exact}
    question_tokens = question_terms(question or "")

    def hits(column: ColumnProfile) -> int:
        """Score the question against the name, then the description and the known values."""
        if not question_tokens:
            return 0
        values = " ".join(
            str(item.value)[:MAX_VALUE_CHARS]
            for item in column.top_values
            if isinstance(item.value, str)
        )
        related = _stems(f"{descriptions.get(column.name, '')} {values}")
        named = _stems(column.name) & question_tokens
        return 2 * len(named) + len((related & question_tokens) - named)

    def sort_key(column: ColumnProfile) -> tuple[Any, ...]:
        is_focus = column.name in focus_exact or column.name.lower() in focus_lower
        question_hits = hits(column)
        has_description = column.name in descriptions
        is_empty = column.name in index.empty or (row_count > 0 and column.non_null_count == 0)
        is_constant = column.name in index.constant or (
            row_count >= 2 and column.non_null_count > 0 and column.distinct_count == 1
        )
        semantic_weight = _SEMANTIC_WEIGHTS.get(column.semantic_type, 0)
        completeness = max(0.0, 100.0 - column.null_pct)
        return (
            is_focus,
            question_hits,
            has_description,
            not is_empty,
            not is_constant,
            semantic_weight,
            completeness,
            -column.position,
        )

    return sorted(columns, key=sort_key, reverse=True)


def _assemble_summary(
    *,
    profile: DatasetProfile,
    checks: DatasetChecks | None,
    index: _ChecksIndex,
    ranked_columns: Sequence[ColumnProfile],
    keep_count: int,
    detail_level: SummaryDetailLevel,
    table_name: str,
    descriptions: Mapping[str, str],
    metrics: Mapping[str, str],
    include_omitted_names: bool = True,
    include_metadata: bool = True,
) -> SchemaSummary:
    selected = sorted(ranked_columns[:keep_count], key=lambda item: item.position)
    selected_positions = {item.position for item in selected}
    omitted_all = [
        column.name
        for column in sorted(profile.columns, key=lambda item: item.position)
        if column.position not in selected_positions
    ]
    truncated = len(omitted_all) > 0
    omitted_preview = omitted_all[:MAX_OMITTED_NAMES] if include_omitted_names else []

    column_summaries = [
        _build_column_summary(column, profile.row_count, detail_level, index, descriptions)
        for column in selected
    ]

    clean_metrics = (
        {
            _sanitize_text(key, 60): _sanitize_text(value, MAX_METRIC_CHARS)
            for key, value in metrics.items()
            if key.strip() and value.strip()
        }
        if include_metadata
        else {}
    )

    notes: list[str] = []
    if include_metadata and checks is not None and checks.duplicate_row_count:
        notes.append(f"{checks.duplicate_row_count} duplicate rows ({checks.duplicate_row_pct}%)")

    return SchemaSummary(
        version=SUMMARY_VERSION,
        table_name=_sanitize_text(table_name, 80) or "dataset",
        row_count=profile.row_count,
        column_count=profile.column_count,
        included_column_count=len(column_summaries),
        detail_level=detail_level,
        truncated=truncated,
        omitted_column_count=len(omitted_all),
        omitted_columns=omitted_preview,
        duplicate_row_count=(
            checks.duplicate_row_count
            if include_metadata and checks is not None and checks.duplicate_row_count
            else None
        ),
        duplicate_row_pct=(
            checks.duplicate_row_pct
            if include_metadata and checks is not None and checks.duplicate_row_count
            else None
        ),
        metrics=clean_metrics,
        columns=column_summaries,
        notes=notes,
    )


def format_schema_json(summary: SchemaSummary) -> str:
    """Serialize a :class:`SchemaSummary` into compact, NaN-free JSON."""
    payload = summary.model_dump(mode="json", exclude_none=True)
    for empty_list_key in ("omitted_columns", "notes"):
        if not payload.get(empty_list_key):
            payload.pop(empty_list_key, None)
    if not payload.get("metrics"):
        payload.pop("metrics", None)
    if not payload.get("truncated"):
        payload.pop("omitted_column_count", None)
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def _format_column_line(column: ColumnSummary) -> str:
    name = _sanitize_text(column.name, 100)
    header = f"- {name} ({column.dtype}, {column.semantic_type})"
    parts: list[str] = []

    if column.null_pct is not None and column.null_pct > 0:
        parts.append(f"nulls {_format_number(column.null_pct)}%")
    if column.distinct_count is not None:
        prefix = "~" if column.distinct_is_approximate else ""
        parts.append(f"distinct {prefix}{column.distinct_count}")
    if column.min is not None or column.max is not None:
        low = _format_scalar(column.min) if column.min is not None else "?"
        high = _format_scalar(column.max) if column.max is not None else "?"
        parts.append(f"range {low}..{high}")
    if column.mean is not None:
        parts.append(f"mean {_format_number(column.mean)}")
    if column.enum_values:
        values = ", ".join(_format_scalar(item) for item in column.enum_values)
        parts.append(f"values [{values}]")
    elif column.sample_values:
        samples = ", ".join(_format_scalar(item) for item in column.sample_values)
        parts.append(f"samples [{samples}]")

    line = f"{header}: {', '.join(parts)}" if parts else header
    if column.warnings:
        line += f" [{', '.join(column.warnings)}]"
    if column.description:
        line += f" — {column.description}"
    return line


def format_schema_text(summary: SchemaSummary) -> str:
    """Render a :class:`SchemaSummary` as compact, single-line-safe prompt text."""
    if summary.truncated:
        header = (
            f"Table: {summary.table_name} ({summary.row_count} rows, {summary.column_count} cols; "
            f"showing {summary.included_column_count} of {summary.column_count})"
        )
    else:
        header = (
            f"Table: {summary.table_name} ({summary.row_count} rows, {summary.column_count} cols)"
        )

    lines = [header]
    if summary.notes:
        lines.append(f"Notes: {'; '.join(summary.notes)}")

    if summary.columns:
        lines.append("Columns:")
        lines.extend(_format_column_line(column) for column in summary.columns)

    if summary.omitted_column_count > 0:
        if summary.omitted_columns:
            names = ", ".join(_sanitize_text(name, 60) for name in summary.omitted_columns)
            remaining = summary.omitted_column_count - len(summary.omitted_columns)
            suffix = f" (+{remaining} more)" if remaining > 0 else ""
            lines.append(f"Omitted ({summary.omitted_column_count}): {names}{suffix}")
        else:
            lines.append(f"Omitted: {summary.omitted_column_count} additional columns")

    if summary.metrics:
        lines.append("Metrics:")
        for metric_name, definition in summary.metrics.items():
            lines.append(f"- {metric_name}: {definition}")

    return "\n".join(lines)


def _render(summary: SchemaSummary, output_format: OutputFormat) -> str:
    if output_format == "json":
        return format_schema_json(summary)
    return format_schema_text(summary)


def build_schema_summary(
    profile: DatasetProfile | Mapping[str, Any],
    checks: DatasetChecks | Mapping[str, Any] | None = None,
    *,
    table_name: str = "dataset",
    column_descriptions: Mapping[str, str] | None = None,
    metrics: Mapping[str, str] | None = None,
    focus_columns: Sequence[str] | None = None,
    question: str | None = None,
    max_chars: int | None = DEFAULT_MAX_CHARS,
    max_columns: int | None = DEFAULT_MAX_COLUMNS,
    output_format: OutputFormat = "text",
) -> SchemaSummary:
    """Build a compact :class:`SchemaSummary` sized for prompt budgets.

    Wide tables are handled in two stages: first reducing per-column detail across all eligible
    columns (``full`` → ``compact`` → ``minimal``), and only then omitting lower-priority columns
    while preserving original column ordering for those retained.
    """
    if max_chars is not None and max_chars <= 0:
        raise ValueError("max_chars must be positive")
    if max_columns is not None and max_columns <= 0:
        raise ValueError("max_columns must be positive")

    parsed_profile, parsed_checks = _coerce_inputs(profile, checks)
    index = _ChecksIndex(parsed_checks)
    descriptions = {
        key: value
        for key, value in (column_descriptions or {}).items()
        if isinstance(value, str) and value.strip()
    }
    metric_map = dict(metrics or {})

    ranked = _rank_columns(
        parsed_profile.columns,
        parsed_profile.row_count,
        index,
        descriptions,
        focus_columns,
        question,
    )
    max_k = len(ranked) if max_columns is None else min(len(ranked), max_columns)

    def make(
        keep_count: int,
        detail_level: SummaryDetailLevel,
        *,
        include_omitted_names: bool = True,
        include_metadata: bool = True,
    ) -> SchemaSummary:
        return _assemble_summary(
            profile=parsed_profile,
            checks=parsed_checks,
            index=index,
            ranked_columns=ranked,
            keep_count=keep_count,
            detail_level=detail_level,
            table_name=table_name,
            descriptions=descriptions,
            metrics=metric_map,
            include_omitted_names=include_omitted_names,
            include_metadata=include_metadata,
        )

    if max_chars is None:
        return make(max_k, "full")

    for level in _DETAIL_LEVELS:
        candidate = make(max_k, level)
        if len(_render(candidate, output_format)) <= max_chars:
            return candidate

    low, high = 0, max_k
    best_summary: SchemaSummary | None = None
    while low <= high:
        mid = (low + high) // 2
        candidate = make(mid, "minimal")
        if len(_render(candidate, output_format)) <= max_chars:
            best_summary = candidate
            low = mid + 1
        else:
            high = mid - 1

    if best_summary is not None:
        return best_summary

    for include_omitted, include_meta in ((False, True), (False, False)):
        low, high = 0, max_k
        while low <= high:
            mid = (low + high) // 2
            candidate = make(
                mid,
                "minimal",
                include_omitted_names=include_omitted,
                include_metadata=include_meta,
            )
            if len(_render(candidate, output_format)) <= max_chars:
                best_summary = candidate
                low = mid + 1
            else:
                high = mid - 1
        if best_summary is not None:
            return best_summary

    minimal_fallback = make(0, "minimal", include_omitted_names=False, include_metadata=False)
    if output_format == "json":
        minimum_len = len(format_schema_json(minimal_fallback))
        raise ValueError(
            f"max_chars={max_chars} is too small for a valid JSON schema summary "
            f"(minimum {minimum_len} chars)"
        )
    return minimal_fallback


def build_schema_text(
    profile: DatasetProfile | Mapping[str, Any],
    checks: DatasetChecks | Mapping[str, Any] | None = None,
    *,
    table_name: str = "dataset",
    column_descriptions: Mapping[str, str] | None = None,
    metrics: Mapping[str, str] | None = None,
    focus_columns: Sequence[str] | None = None,
    question: str | None = None,
    max_chars: int | None = DEFAULT_MAX_CHARS,
    max_columns: int | None = DEFAULT_MAX_COLUMNS,
) -> str:
    """Build and render a compact text schema summary strictly capped at ``max_chars``."""
    summary = build_schema_summary(
        profile,
        checks,
        table_name=table_name,
        column_descriptions=column_descriptions,
        metrics=metrics,
        focus_columns=focus_columns,
        question=question,
        max_chars=max_chars,
        max_columns=max_columns,
        output_format="text",
    )
    rendered = format_schema_text(summary)
    if max_chars is not None and len(rendered) > max_chars:
        if max_chars == 1:
            return rendered[:1]
        return f"{rendered[: max_chars - 1].rstrip()}…"
    return rendered


def build_schema_json(
    profile: DatasetProfile | Mapping[str, Any],
    checks: DatasetChecks | Mapping[str, Any] | None = None,
    *,
    table_name: str = "dataset",
    column_descriptions: Mapping[str, str] | None = None,
    metrics: Mapping[str, str] | None = None,
    focus_columns: Sequence[str] | None = None,
    question: str | None = None,
    max_chars: int | None = DEFAULT_MAX_CHARS,
    max_columns: int | None = DEFAULT_MAX_COLUMNS,
) -> str:
    """Build and render a compact JSON schema summary strictly capped at ``max_chars``."""
    summary = build_schema_summary(
        profile,
        checks,
        table_name=table_name,
        column_descriptions=column_descriptions,
        metrics=metrics,
        focus_columns=focus_columns,
        question=question,
        max_chars=max_chars,
        max_columns=max_columns,
        output_format="json",
    )
    return format_schema_json(summary)
