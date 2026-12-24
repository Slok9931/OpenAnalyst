"""The semantic layer: terms such as "revenue = price × quantity", defined once.

A formula is checked when it is saved. When a question is asked, the formulas whose columns
the dataset has are written with its spelling of the names and added to the schema.
"""

from collections.abc import Mapping
from typing import cast
from uuid import UUID

import sqlglot
from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlglot import exp
from sqlglot.errors import SqlglotError

from app.data.sql_validator import SQLValidationError, check_functions, validate_sql
from app.models import Dataset, Metric

MAX_METRICS = 50
TABLE = "dataset"
_SYMBOLS = str.maketrans({"×": "*", "·": "*", "÷": "/", "−": "-", "–": "-"})


class MetricError(ValueError):
    """The message is safe to show."""


def _parse(expression: str) -> exp.Expression:
    try:
        tree = sqlglot.parse_one(f"SELECT {expression} AS metric FROM {TABLE}", read="duckdb")
    except SqlglotError:
        raise MetricError(
            'This is not a formula. Write it like price * quantity or SUM("unit price")'
        ) from None
    plain = (
        isinstance(tree, exp.Select)
        and len(tree.expressions) == 1
        and isinstance(tree.expressions[0], exp.Alias)
        and not {key for key, value in tree.args.items() if value}
        - {"kind", "expressions", "from", "from_"}
        and not tree.find(exp.Subquery)
        and all(isinstance(star.parent, exp.Count) for star in tree.find_all(exp.Star))
        and len(list(tree.find_all(exp.Query))) == 1
        and len(list(tree.find_all(exp.Table))) == 1
    )
    if not plain:
        raise MetricError("Write one formula, without a query. The only use of * alone is COUNT(*)")
    if any(column.table for column in tree.find_all(exp.Column)):
        raise MetricError("Use column names on their own, without a table name")
    try:
        check_functions(cast(exp.Expression, tree))
    except SQLValidationError as error:
        raise MetricError(str(error)) from None
    formula: exp.Expression = tree.expressions[0].this
    return formula


def columns_of(expression: str) -> list[str]:
    return list(dict.fromkeys(c.name for c in _parse(expression).find_all(exp.Column)))


def clean_expression(text: str) -> str:
    """Accept × and ÷, and check that this is one formula over columns."""
    expression = " ".join(text.translate(_SYMBOLS).split())
    if not columns_of(expression):
        raise MetricError("A formula needs at least one column")
    return expression


def fit_to(expression: str, columns: Mapping[str, str]) -> str:
    """The formula for one dataset, with real column names in quotes. Raises if it cannot work."""
    formula = _parse(expression).copy()
    real = {name.lower(): name for name in columns}
    missing = [name for name in columns_of(expression) if name.lower() not in real]
    if missing:
        raise MetricError(f"Missing: {', '.join(missing)}")
    for column in [formula, *formula.find_all(exp.Column)]:
        if isinstance(column, exp.Column):
            column.set("this", exp.to_identifier(real[column.name.lower()], quoted=True))
    sql = formula.sql(dialect="duckdb")
    try:
        validate_sql(f"SELECT {sql} AS metric FROM {TABLE}", columns, table_name=TABLE)
    except SQLValidationError as error:
        raise MetricError(str(error)) from None
    return sql


def list_metrics(db: Session, owner_id: UUID) -> list[Metric]:
    query = select(Metric).where(Metric.owner_id == owner_id).order_by(Metric.name_key)
    return list(db.scalars(query))


def metrics_for(
    db: Session, owner_id: UUID, dataset: Dataset, columns: Mapping[str, str]
) -> dict[str, str]:
    """The formulas to tell the model. One set on the dataset itself wins over a shared one."""
    found = {}
    for metric in list_metrics(db, owner_id):
        try:
            found[metric.name] = fit_to(metric.expression, columns)
        except MetricError:
            continue
    own = dataset.metrics or {}
    names = {name.strip().lower() for name in own}
    return {**{k: v for k, v in found.items() if k.lower() not in names}, **own}
