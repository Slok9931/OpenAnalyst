"""Check model-written SQL before it runs.

`sqlglot` enforces the safety rules: one SELECT, known tables, listed functions, a row limit.
DuckDB then binds the query against empty copies of the tables, which catches unknown
columns and type errors without reading any data.
"""

import re
from collections.abc import Iterable, Mapping

import duckdb
import sqlglot
from sqlglot import exp
from sqlglot.errors import SqlglotError

from app.data.sql_checks import binding_hint, type_problem

DEFAULT_MAX_ROWS = 1000
MAX_SQL_CHARS = 10_000

ALLOWED_FUNCTIONS = frozenset(
    {
        "Abs",
        "And",
        "ArgMax",
        "ArgMin",
        "Avg",
        "Case",
        "Cast",
        "Ceil",
        "Coalesce",
        "Concat",
        "ConcatWs",
        "Contains",
        "Corr",
        "Count",
        "CountIf",
        "CurrentDate",
        "CurrentTimestamp",
        "DateAdd",
        "DateDiff",
        "DateSub",
        "DateTrunc",
        "Day",
        "DayOfMonth",
        "DayOfWeek",
        "DayOfYear",
        "Dayname",
        "DenseRank",
        "Exists",
        "Exp",
        "Extract",
        "First",
        "FirstValue",
        "Floor",
        "Greatest",
        "GroupConcat",
        "Hour",
        "If",
        "Initcap",
        "Lag",
        "Last",
        "LastValue",
        "Lead",
        "Least",
        "Left",
        "Length",
        "Ln",
        "Log",
        "Lower",
        "Max",
        "Median",
        "Min",
        "Minute",
        "Mod",
        "Mode",
        "Month",
        "Monthname",
        "NthValue",
        "Ntile",
        "Nullif",
        "Or",
        "PercentRank",
        "PercentileCont",
        "PercentileDisc",
        "Pow",
        "Quantile",
        "Quarter",
        "Rank",
        "RegexpExtract",
        "RegexpLike",
        "RegexpReplace",
        "Replace",
        "Right",
        "Round",
        "RowNumber",
        "Second",
        "Sign",
        "SplitPart",
        "Sqrt",
        "StartsWith",
        "Stddev",
        "StddevPop",
        "StddevSamp",
        "StrPosition",
        "StrToDate",
        "StrToTime",
        "Substring",
        "Sum",
        "TimeToStr",
        "TimestampTrunc",
        "Trim",
        "TryCast",
        "Upper",
        "VarPop",
        "Variance",
        "Week",
        "Year",
        "Xor",
        "datepart",
        "date_part",
        "ends_with",
        "isodow",
        "month_name",
        "strptime",
        "try_strptime",
    }
)


class SQLValidationError(Exception):
    """The query is not allowed or does not fit the table."""


class DestructiveSQLError(SQLValidationError):
    pass


_WRITES = (
    exp.DML,
    exp.DDL,
    exp.Command,
    exp.Into,
    exp.Drop,
    exp.Alter,
    exp.TruncateTable,
    exp.Attach,
    exp.Detach,
    exp.Pragma,
    exp.Set,
)


def check_functions(tree: exp.Expression) -> None:
    for node in tree.find_all(exp.Func):
        name = node.name.lower() if isinstance(node, exp.Anonymous) else type(node).__name__
        if name not in ALLOWED_FUNCTIONS:
            raise SQLValidationError(f"Function is not allowed: {name}")


def _rewrite_duckdb_unsupported_functions(tree: exp.Expression) -> None:
    """Rewrite safe analytical functions that DuckDB does not implement natively."""
    for bucket in list(tree.find_all(exp.WidthBucket)):
        value = bucket.this.copy()
        minimum = bucket.args["min_value"].copy()
        maximum = bucket.args["max_value"].copy()
        count = bucket.args["num_buckets"].copy()
        scaled_value = exp.Div(
            this=exp.Mul(
                this=exp.Paren(this=exp.Sub(this=value.copy(), expression=minimum.copy())),
                expression=count.copy(),
            ),
            expression=exp.Paren(this=exp.Sub(this=maximum.copy(), expression=minimum.copy())),
        )
        bucket.replace(
            exp.Case(
                ifs=[
                    exp.If(
                        this=exp.LT(this=value.copy(), expression=minimum.copy()),
                        true=exp.Literal.number(0),
                    ),
                    exp.If(
                        this=exp.GTE(this=value.copy(), expression=maximum.copy()),
                        true=exp.Add(this=count.copy(), expression=exp.Literal.number(1)),
                    ),
                ],
                default=exp.Add(
                    this=exp.Floor(this=scaled_value), expression=exp.Literal.number(1)
                ),
            )
        )


def _check_tables(tree: exp.Query, tables: Iterable[str]) -> None:
    """Allow only the given tables and CTEs defined earlier in the top-level WITH."""
    with_ = tree.args.get("with_") or tree.args.get("with")
    if len(list(tree.find_all(exp.With))) > (1 if with_ else 0):
        raise SQLValidationError("WITH is only allowed at the start of the query")
    if with_ is not None and with_.args.get("recursive"):
        raise SQLValidationError("Recursive queries are not allowed")

    allowed = {name.lower() for name in tables}
    checked: set[int] = set()

    def check(node: exp.Expr) -> None:
        for table in node.find_all(exp.Table):
            if id(table) in checked:
                continue
            checked.add(id(table))
            if not isinstance(table.this, exp.Identifier):
                raise SQLValidationError("Table functions are not allowed")
            if table.db or table.catalog or table.name.lower() not in allowed:
                raise SQLValidationError(f"Unknown table: {table.sql(dialect='duckdb')}")

    for cte in with_.expressions if with_ else []:
        check(cte.this)
        allowed.add(cte.alias.lower())
    check(tree)


def _apply_row_limit(tree: exp.Query, max_rows: int) -> exp.Query:
    limit = tree.args.get("limit")
    if isinstance(limit, exp.Limit) and not limit.args.get("limit_options"):
        value = limit.expression
        if isinstance(value, exp.Literal) and value.is_int and int(value.this) <= max_rows:
            return tree
    return tree.limit(max_rows)


def _bind(sql: str, tables: Mapping[str, Mapping[str, str]]) -> None:
    def quote(name: str) -> str:
        return '"' + name.replace('"', '""') + '"'

    with duckdb.connect(config={"enable_external_access": False}) as connection:
        for table_name, columns in tables.items():
            fields = ", ".join(f"{quote(name)} {dtype}" for name, dtype in columns.items())
            connection.execute(f"CREATE TABLE {quote(table_name)} ({fields})")
        try:
            connection.execute(f"EXPLAIN {sql}")
        except duckdb.Error as error:
            raise SQLValidationError(str(error)) from error


_NOISE = re.compile(r"\n\s*(?:Candidate functions:|LINE \d+:)")
_ERROR_KIND = re.compile(r"^(?:Binder|Catalog|Parser|Conversion) Error: ")


def plain_message(error: SQLValidationError) -> str:
    """The part of the message that helps a person. Models get all of it."""
    text = _NOISE.split(str(error))[0]
    hint, _, _ = text.partition("\nBinder Error: ")
    return _ERROR_KIND.sub("", hint).strip()


def merge_columns(
    columns: Mapping[str, str], others: Mapping[str, Mapping[str, str]]
) -> dict[str, str]:
    """Every column that has one type, whichever table it is in."""
    merged: dict[str, set[str]] = {}
    for table in (columns, *others.values()):
        for name, dtype in table.items():
            merged.setdefault(name, set()).add(dtype)
    return {name: next(iter(types)) for name, types in merged.items() if len(types) == 1}


def _all_columns(others: Mapping[str, Mapping[str, str]] | None) -> dict[str, str]:
    return {name: dtype for table in (others or {}).values() for name, dtype in table.items()}


def validate_sql(
    sql: str,
    columns: Mapping[str, str],
    *,
    table_name: str = "dataset",
    max_rows: int = DEFAULT_MAX_ROWS,
    others: Mapping[str, Mapping[str, str]] | None = None,
) -> str:
    """Return the query to execute, rewritten from its parse tree.

    `columns` maps each column name of the table to its DuckDB type. `others` holds the same for
    each further table that the query may read.
    """
    if len(sql) > MAX_SQL_CHARS:
        raise SQLValidationError("The query is too long")
    try:
        statements = [s for s in sqlglot.parse(sql, read="duckdb") if s is not None]
    except (SqlglotError, RecursionError) as error:
        raise SQLValidationError("The query could not be parsed") from error
    if any(statement.find(*_WRITES) for statement in statements):
        raise DestructiveSQLError("Only SELECT queries are allowed")
    if len(statements) != 1:
        raise SQLValidationError("Exactly one query is allowed")
    tree = statements[0]
    if not isinstance(tree, (exp.Select, exp.SetOperation)):
        raise SQLValidationError("Only SELECT queries are allowed")
    if tree.find(exp.DML, exp.DDL, exp.Command, exp.Into, exp.Lock):
        raise SQLValidationError("Only SELECT queries are allowed")

    _rewrite_duckdb_unsupported_functions(tree)
    check_functions(tree)
    _check_tables(tree, [table_name, *(others or {})])
    safe = _apply_row_limit(tree, max_rows).sql(dialect="duckdb", comments=False)
    if problem := type_problem(tree, merge_columns(columns, others or {})):
        raise SQLValidationError(problem)
    try:
        _bind(safe, {table_name: columns, **(others or {})})
    except SQLValidationError as error:
        if hint := binding_hint(tree, {**columns, **_all_columns(others)}):
            raise SQLValidationError(f"{hint}\n{error}") from error
        raise
    return safe
