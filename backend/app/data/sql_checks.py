"""Turn likely SQL mistakes into messages that say how to fix them.

The messages go to the user and, through the repair loop, back to the model.
"""

from collections.abc import Mapping
from difflib import get_close_matches

import duckdb
from sqlglot import exp

_NUMBERS = (
    "TINYINT",
    "SMALLINT",
    "INTEGER",
    "BIGINT",
    "HUGEINT",
    "UTINYINT",
    "USMALLINT",
    "UINTEGER",
    "UBIGINT",
    "FLOAT",
    "DOUBLE",
    "DECIMAL",
)
_COMPARISONS = (exp.EQ, exp.NEQ, exp.GT, exp.GTE, exp.LT, exp.LTE)


def _aliases(tree: exp.Query) -> set[str]:
    """Names the query defines itself. They can hide a column of the table."""
    names = {node.alias.lower() for node in tree.find_all(exp.Alias)}
    for alias in tree.find_all(exp.TableAlias):
        names.update(column.name.lower() for column in alias.columns)
    return names


def _comparisons(tree: exp.Query) -> list[tuple[exp.Expr, exp.Expr]]:
    """Every (left, right) pair the query compares, including IN and BETWEEN."""
    pairs: list[tuple[exp.Expr, exp.Expr]] = []
    for node in tree.find_all(*_COMPARISONS):
        pairs += [(node.this, node.expression), (node.expression, node.this)]
    for member in tree.find_all(exp.In):
        pairs += [(member.this, value) for value in member.expressions]
    for between in tree.find_all(exp.Between):
        pairs += [(between.this, between.args["low"]), (between.this, between.args["high"])]
    return pairs


def type_problem(tree: exp.Query, columns: Mapping[str, str]) -> str | None:
    """Find a column compared with a value its type cannot hold.

    DuckDB often reports this only while the query runs.
    """
    types = {name.lower(): (name, dtype) for name, dtype in columns.items()}
    hidden = _aliases(tree)
    with duckdb.connect(config={"enable_external_access": False}) as connection:
        for column, value in _comparisons(tree):
            if not isinstance(column, exp.Column) or not isinstance(value, exp.Literal):
                continue
            key = column.name.lower()
            if key not in types or key in hidden:
                continue
            name, dtype = types[key]
            base = dtype.upper().split("(")[0]
            if base == "VARCHAR" and not value.is_string:
                return (
                    f'Column "{name}" is text but is compared with the number {value.this}. '
                    f'Quote the value, or use TRY_CAST("{name}" AS DOUBLE).'
                )
            typed = base in _NUMBERS or base == "DATE" or base.startswith("TIMESTAMP")
            if typed and value.is_string:
                row = connection.execute(
                    f"SELECT TRY_CAST(? AS {dtype}) IS NULL", [value.this]
                ).fetchone()
                if row and row[0]:
                    return f"Column \"{name}\" is {dtype}, so it cannot be compared with '{value.this}'."
    return None


def binding_hint(tree: exp.Query, columns: Mapping[str, str]) -> str | None:
    """Explain why DuckDB rejected a query. Call only after it has."""
    by_lower = {name.lower(): name for name in columns}
    hidden = _aliases(tree)
    for column in tree.find_all(exp.Column):
        key = column.name.lower()
        if not key or key == "*" or key in by_lower or key in hidden:
            continue
        close = get_close_matches(key, list(by_lower), n=1, cutoff=0.6)
        suggestion = f' Did you mean "{by_lower[close[0]]}"?' if close else ""
        return f'Column "{column.name}" does not exist.{suggestion}'
    for node in tree.find_all(exp.Sum, exp.Avg, exp.Median, exp.Stddev, exp.Variance):
        target = node.this
        if isinstance(target, exp.Column) and target.name.lower() in by_lower:
            name = by_lower[target.name.lower()]
            if columns[name] == "VARCHAR":
                return (
                    f'Column "{name}" is text, so it cannot be totalled or averaged. '
                    f'Use TRY_CAST("{name}" AS DOUBLE) if it holds numbers.'
                )
    return None
