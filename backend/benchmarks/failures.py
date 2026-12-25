"""Say why a question failed, by comparing the query with the reference query.

Two correct queries can look very different, so this only runs on answers whose rows were wrong.
It names the first difference it finds, which is a lead for a person and not a proof.
"""

from enum import StrEnum

import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError


class Cause(StrEnum):
    DID_NOT_ASK = "did_not_ask"  # Vague, and answered with a guess.
    ASKED_NEEDLESSLY = "asked_needlessly"  # Clear, and answered with a question.
    PROVIDER_ERROR = "provider_error"
    REFUSED = "refused"  # The model said that the data cannot answer it.
    QUERY_FAILED = "query_failed"  # No query passed the checks and ran.
    MESSY_VALUES = "messy_values"  # Spaces, letter case or symbols in the cells were left as is.
    GROUPING = "wrong_grouping"
    FILTER = "wrong_filter"
    COLUMN = "wrong_column"
    CALCULATION = "wrong_calculation"
    ORDER = "wrong_order_or_limit"
    OTHER = "other"


# What cleans a cell, and what each one removes.
_CLEANING: dict[type[exp.Expr], str] = {
    exp.Trim: "spaces",
    exp.Lower: "case",
    exp.Upper: "case",
    exp.ILike: "case",
    exp.Replace: "symbols",
    exp.RegexpReplace: "symbols",
    exp.Substring: "symbols",
}


def _names(nodes: list[exp.Expr], aliases: dict[str, exp.Expr]) -> set[str]:
    """The columns behind some expressions, looking through aliases of the SELECT list."""
    found: set[str] = set()
    for node in nodes:
        for column in node.find_all(exp.Column):
            name = column.name.lower()
            behind = aliases.get(name)
            found |= {c.name.lower() for c in behind.find_all(exp.Column)} if behind else {name}
    return found


class _Shape:
    def __init__(self, sql: str) -> None:
        tree = sqlglot.parse_one(sql, read="duckdb")
        aliases = {item.alias.lower(): item.this for item in tree.find_all(exp.Alias)}
        self.grouping: set[str] = set()
        for group in tree.find_all(exp.Group):
            select = group.parent
            for item in group.expressions:
                if isinstance(item, exp.Literal) and item.is_int and isinstance(select, exp.Select):
                    position = int(item.this) - 1
                    if position < len(select.expressions):
                        item = select.expressions[position]
                self.grouping |= _names([item], aliases)
        for window in tree.find_all(exp.Window):
            self.grouping |= _names(window.args.get("partition_by") or [], aliases)
        filters = list(tree.find_all(exp.Where, exp.Having, exp.Filter, exp.If))
        self.filter_columns = _names(list(filters), aliases)
        self.filter_values = {
            str(literal.this).strip("%").lower()
            for node in filters
            for literal in node.find_all(exp.Literal)
        }
        self.columns = _names([tree], aliases) - set(aliases)
        self.aggregates = {type(node).__name__ for node in tree.find_all(exp.AggFunc)}
        self.cleaning = {_CLEANING[type(node)] for node in tree.find_all(*_CLEANING)}
        # COUNT(DISTINCT x) is not COUNT(x), and a rounded number is another number.
        self.details = {type(node).__name__ for node in tree.find_all(exp.Distinct)} | {
            node.args["decimals"].sql() if node.args.get("decimals") else "0"
            for node in tree.find_all(exp.Round)
        }
        self.ordered = tree.args.get("order") is not None or tree.find(exp.Window) is not None
        limit = tree.args.get("limit")
        self.limit = limit.expression.sql() if isinstance(limit, exp.Limit) else None


def compare_queries(expected: str, actual: str) -> Cause:
    try:
        want, got = _Shape(expected), _Shape(actual)
    except SqlglotError:
        return Cause.OTHER
    # A filter that is missing matters more than one written in another way.
    if not want.filter_values <= got.filter_values or not want.filter_columns <= got.filter_columns:
        return Cause.FILTER
    if not want.cleaning <= got.cleaning:
        return Cause.MESSY_VALUES
    if want.grouping != got.grouping:
        return Cause.GROUPING
    if not want.columns <= got.columns:
        return Cause.COLUMN
    if want.aggregates != got.aggregates:
        return Cause.CALCULATION
    if got.filter_values - want.filter_values or got.filter_columns - want.filter_columns:
        return Cause.FILTER
    if want.details != got.details:
        return Cause.CALCULATION
    # The app adds a limit of its own, so only a limit that was asked for counts.
    if want.ordered and not got.ordered or want.limit and want.limit != got.limit:
        return Cause.ORDER
    return Cause.OTHER
