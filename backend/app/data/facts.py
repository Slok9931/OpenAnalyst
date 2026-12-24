"""Work out figures about a result, so a model can compare rows without doing arithmetic.

A total or a share is only given when the query makes it meaningful: averages do not add up, and
the rows of a "top 10" are not everything.
"""

import math
import re
from collections.abc import Sequence
from datetime import date
from typing import Any

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

from app.data.query_runner import QueryResult
from app.data.visualization import column_kind

MAX_MEASURES = 3
MAX_LABEL_CHARS = 100
MIN_ROWS_FOR_TOP_THREE = 6
MAX_TOTAL_ERROR = 0.001
EXACT = 99
_ID = re.compile(r"(?:^|_)id$", re.IGNORECASE)
_YEAR = re.compile(r"(?:^|_)year$", re.IGNORECASE)  # Shown without a thousands separator.
_MIDNIGHT = re.compile(r"[T ]00:00:00(?:\.0+)?$")
_MONTH_START = re.compile(r"\d{4}-\d\d-01")


def format_number(value: float) -> str:
    if isinstance(value, int) or float(value).is_integer():
        return f"{int(value):,}"
    if abs(value) < 1:
        return f"{value:.4g}"
    return f"{value:,.2f}".rstrip("0").rstrip(".")


def format_value(name: str, value: Any) -> str:
    if value is None:
        return "(missing)"
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, int | float):
        return str(value) if _YEAR.search(name) else format_number(value)
    text = _MIDNIGHT.sub("", str(value))
    if "month" in name.lower() and _MONTH_START.fullmatch(text):
        return f"{date.fromisoformat(text):%B %Y}"
    return text[:MAX_LABEL_CHARS]


def _precision(expression: exp.Expr) -> int | None:
    """The decimals the values of the groups were rounded to, or None if they do not add up.

    Only sums and counts add up. An unrounded value has EXACT decimals.
    """
    decimals = EXACT
    while not isinstance(expression, exp.Sum | exp.Count):
        if isinstance(expression, exp.Round):
            places = expression.args.get("decimals")
            text = "0" if places is None else places.sql(dialect="duckdb").replace(" ", "")
            if not re.fullmatch(r"-?\d+", text):
                return None
            decimals = min(decimals, int(text))
        elif isinstance(expression, exp.Cast):  # Also TRY_CAST.
            if expression.to.is_type(*exp.DataType.INTEGER_TYPES):
                decimals = min(decimals, 0)
            elif not expression.to.is_type("double", "float"):
                return None
        elif not isinstance(expression, exp.Alias | exp.Paren | exp.Coalesce | exp.Filter):
            return None
        expression = expression.this
    return None if isinstance(expression.this, exp.Distinct) else decimals


def _total(values: Sequence[float], decimals: int) -> str | None:
    """The total, or an approximate one if adding rounded values could make it wrong."""
    total = math.fsum(values)
    if decimals == EXACT:
        return format_number(round(total, 6))
    error = len(values) * 0.5 * 10.0**-decimals
    if error > abs(total) * MAX_TOTAL_ERROR:
        return None
    return f"about {format_number(round(total, -math.ceil(math.log10(error * 2))))}"


def _additive_columns(sql: str, result: QueryResult) -> dict[int, int]:
    """The columns whose total covers everything the query reads, and how far they are rounded."""
    try:
        tree = sqlglot.parse_one(sql, read="duckdb")
    except (SqlglotError, RecursionError):
        return {}
    if not isinstance(tree, exp.Select) or len(tree.expressions) != len(result.columns):
        return {}
    group = tree.args.get("group")
    if group is None or group.find(exp.Rollup, exp.Cube, exp.GroupingSets):
        return {}
    if any(tree.args.get(k) for k in ("having", "qualify", "distinct", "offset")):
        return {}
    limit = tree.args.get("limit")
    if limit is not None:
        count = limit.expression if isinstance(limit, exp.Limit) else None
        if not isinstance(count, exp.Literal) or not count.is_int:
            return {}
        if len(result.rows) >= int(count.this):
            return {}
    found = {i: _precision(expression) for i, expression in enumerate(tree.expressions)}
    return {i: decimals for i, decimals in found.items() if decimals is not None}


def _extreme(word: str, name: str, target: float, points: Sequence[tuple[str, float]]) -> str:
    holders = [label for label, value in points if value == target]
    where = holders[0] if len(holders) == 1 else f"shared by {len(holders)} rows"
    return f"{word} {name}: {format_number(target)} ({where})"


def _change(name: str, first: tuple[str, float], last: tuple[str, float]) -> str:
    (start, before), (end, after) = first, last
    difference = after - before
    if difference == 0:
        return f"{name} from {start} to {end}: no change, {format_number(after)} in both"
    text = (
        f"{name} from {start} to {end}: {format_number(before)} to {format_number(after)}, "
        f"{'up' if difference > 0 else 'down'} {format_number(round(abs(difference), 6))}"
    )
    if before > 0:
        text += f" ({abs(difference) / before * 100:.1f}%)"
    return text


def _is_number(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)


def describe_result(result: QueryResult, sql: str) -> list[str]:
    """Highest and lowest, totals and shares, and the change over time, in plain words."""
    if len(result.rows) < 2:
        return []
    kinds = [
        "time" if _YEAR.search(column.name) else column_kind(column.name, column.dtype)
        for column in result.columns
    ]
    names = [column.name for column in result.columns]
    measures = [i for i, kind in enumerate(kinds) if kind == "number" and not _ID.search(names[i])]
    labels = [i for i, kind in enumerate(kinds) if kind in {"time", "category"}]
    if not labels or not measures:
        return []
    additive = _additive_columns(sql, result)
    keys = [tuple(row[i] for i in labels) for row in result.rows]
    over_time = (
        len(labels) == 1
        and kinds[labels[0]] == "time"
        and len(set(keys)) == len(keys)
        and (None,) not in keys
    )
    rows = sorted(result.rows, key=lambda row: row[labels[0]]) if over_time else result.rows

    facts: list[str] = []
    for i in measures[:MAX_MEASURES]:
        name = names[i].replace("_", " ")
        points = [
            (" / ".join(format_value(names[j], row[j]) for j in labels), row[i])
            for row in rows
            if _is_number(row[i])
        ]
        if len(points) < 2:
            continue
        values = [value for _, value in points]
        high, low = max(values), min(values)
        if high == low:
            facts.append(f"{name}: {format_number(high)} in every row")
            continue
        facts.append(_extreme("Highest", name, high, points))
        facts.append(_extreme("Lowest", name, low, points))
        if over_time:
            facts.append(_change(name, points[0], points[-1]))
            if len(points) > 2:
                facts.append(_change(name, points[-2], points[-1]))
        if i not in additive:
            continue
        total = math.fsum(values)
        if text := _total(values, additive[i]):
            facts.append(f"Total {name}: {text}")
        if over_time or low < 0:
            continue
        facts.append(f"Share of the highest {name} in the total: {high / total * 100:.1f}%")
        if len(values) >= MIN_ROWS_FOR_TOP_THREE:
            top = math.fsum(sorted(values)[-3:])
            facts.append(f"Share of the 3 highest {name} in the total: {top / total * 100:.1f}%")
    return facts
