"""Say what an answer took for granted: filters, dates, missing values and cut-offs.

Everything is read from the query that ran and the profile of the data. The model is not asked,
so an assumption is never invented and a wrong filter shows up here.
"""

from collections.abc import Iterator, Mapping
from typing import Any, Literal

import sqlglot
from pydantic import BaseModel
from sqlglot import exp
from sqlglot.errors import SqlglotError

from app.data.sql_validator import DEFAULT_MAX_ROWS

MAX_ASSUMPTIONS = 12


class Assumption(BaseModel):
    kind: Literal["filter", "dates", "missing", "conversion", "rows"]
    text: str


def _conditions(tree: exp.Expr) -> Iterator[exp.Expr]:
    """Each part of every WHERE, HAVING and QUALIFY that must hold."""
    for clause in tree.find_all(exp.Where, exp.Having, exp.Qualify):
        condition = clause.this
        yield from condition.flatten() if isinstance(condition, exp.And) else [condition]


def _is_not_null(condition: exp.Expr) -> str | None:
    if isinstance(condition, exp.Not) and isinstance(condition.this, exp.Is):
        test = condition.this
        if isinstance(test.this, exp.Column) and isinstance(test.expression, exp.Null):
            return test.this.name
    return None


def _dropped_by_joins(tree: exp.Expr) -> Iterator[str]:
    """Inner joins between two files leave out the rows that match nothing."""
    ctes = {cte.alias.lower() for cte in tree.find_all(exp.CTE)}
    for select in tree.find_all(exp.Select):
        source = select.args.get("from_") or select.args.get("from")
        first = source.this if source is not None else None
        for join in select.args.get("joins") or []:
            second = join.this
            if join.side or join.kind.upper() == "CROSS":
                continue
            if (
                isinstance(first, exp.Table)
                and first.name.lower() not in ctes
                and isinstance(second, exp.Table)
                and second.name.lower() not in ctes
            ):
                names = [first.name, second.name]
                if names[0] != names[1]:
                    yield f'Only rows that "{names[0]}" and "{names[1]}" have in common count.'


def _share(count: int, total: int) -> str:
    percent = count / total * 100 if total else 0.0
    return f"{count:,} of {total:,} rows ({percent:.1f}%)" if percent >= 0.1 else f"{count:,} rows"


def describe_assumptions(
    sql: str, profile: Mapping[str, Any] | None, returned_rows: int | None = None
) -> list[Assumption]:
    try:
        tree = sqlglot.parse_one(sql, read="duckdb")
    except (SqlglotError, RecursionError):
        return []
    profile = profile or {}
    total = int(profile.get("row_count") or 0)
    columns = {column["name"].lower(): column for column in profile.get("columns", [])}
    dates = {key for key, column in columns.items() if column["semantic_type"] == "datetime"}
    found: list[Assumption] = []

    def add(kind: str, text: str) -> None:
        item = Assumption.model_validate({"kind": kind, "text": text})
        if item not in found:
            found.append(item)

    required: set[str] = set()
    dated = False
    for condition in _conditions(tree):
        used = {column.name.lower() for column in condition.find_all(exp.Column)}
        if name := _is_not_null(condition):
            required.add(name.lower())
            add("missing", f'Rows without a "{name}" are left out.')
            continue
        dated = dated or bool(used & dates)
        text = condition.sql(dialect="duckdb")
        add("dates" if used & dates else "filter", f"Only rows where {text}")

    for text in _dropped_by_joins(tree):
        add("rows", text)
    if not dated:
        for key in sorted(dates):
            low, high = columns[key].get("min"), columns[key].get("max")
            if low and high:
                name = columns[key]["name"]
                add("dates", f'All dates are included: "{name}" runs from {low} to {high}.')

    def rows_of(name: str) -> int:
        """The rows of the table that has this column, which need not be the main one."""
        column = columns[name.lower()]
        if "non_null_count" not in column:
            return total
        return int(column["non_null_count"]) + int(column.get("null_count") or 0)

    def missing(node: exp.Expr) -> Iterator[tuple[str, int]]:
        for column in node.find_all(exp.Column):
            key = column.name.lower()
            count = int(columns.get(key, {}).get("null_count") or 0)
            if count and key not in required:
                yield columns[key]["name"], count

    for default in tree.find_all(exp.Coalesce):
        for name, _ in missing(default.this):
            value = ", ".join(item.sql(dialect="duckdb") for item in default.expressions)
            add("missing", f'A missing "{name}" counts as {value}.')
            required.add(name.lower())
    for aggregate in tree.find_all(exp.AggFunc):
        for name, count in missing(aggregate):
            add(
                "missing",
                f'"{name}" is missing in {_share(count, rows_of(name))}, which are ignored.',
            )
    for group in tree.find_all(exp.Group):
        for item in group.expressions:
            # GROUP BY 1 means the first selected column.
            select = group.parent
            if isinstance(item, exp.Literal) and item.is_int and isinstance(select, exp.Select):
                position = int(item.this) - 1
                if not 0 <= position < len(select.expressions):
                    continue
                item = select.expressions[position]
            for name, count in missing(item):
                add(
                    "missing",
                    f'"{name}" is missing in {_share(count, rows_of(name))}, shown as one group.',
                )

    for cast in tree.find_all(exp.TryCast):
        if isinstance(cast.this, exp.Column):
            kind = cast.args["to"].sql(dialect="duckdb")
            add(
                "conversion",
                f'Values of "{cast.this.name}" that are not a valid {kind} are ignored.',
            )

    duplicates = int((profile.get("checks") or {}).get("duplicate_row_count") or 0)
    if duplicates and tree.find(exp.Sum, exp.Avg, exp.Count):
        add("rows", f"{duplicates:,} duplicate rows are included in the figures.")
    limit = tree.args.get("limit")
    if isinstance(limit, exp.Limit) and isinstance(limit.expression, exp.Literal):
        count = int(limit.expression.this)
        if returned_rows is None or returned_rows >= count:
            cut = count == DEFAULT_MAX_ROWS
            add(
                "rows",
                (
                    f"The result is cut off at {count:,} rows."
                    if cut
                    else f"Only the first {count:,} rows are kept."
                ),
            )
    return found[:MAX_ASSUMPTIONS]
