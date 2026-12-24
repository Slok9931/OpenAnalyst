"""Suggest fixes for messy data, and apply the ones the user approved.

The original file is never changed. Each version is built from it by replaying the approved
steps in order, so undoing any one of them is replaying the rest.
"""

from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any, get_args

import duckdb

from app.data.query_runner import QueryResult
from app.data.text_dates import find_date_ways
from app.data.timeseries import quote
from app.schemas.cleaning import CleaningStep, CleaningSuggestion, DateFormat, Operation

PLACEHOLDERS = ("n/a", "na", "null", "none", "nan", "-", "--", "?", "#n/a")
MIN_PARSED_SHARE = 0.9
MAX_SPELLING_VALUES = 1000
# Later steps rely on earlier ones: "12 " and "n/a" must be tidied before they are converted.
ORDER: tuple[Operation, ...] = get_args(Operation)
_INTEGERS = {"TINYINT", "SMALLINT", "INTEGER", "BIGINT", "HUGEINT"}

_NUMBER = r"[-+]?\s*[$€£¥₹]?\s*[-+]?(\d{1,3}(,\d{3})+|\d+)?(\.\d+)?\s*%?"


class CleaningError(ValueError):
    """A step does not fit the data. The message is for the user."""


def _literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _types(connection: duckdb.DuckDBPyConnection, table: str) -> dict[str, str]:
    return {str(row[0]): str(row[1]) for row in connection.execute(f"DESCRIBE {table}").fetchall()}


def _is_number(dtype: str) -> bool:
    return dtype in _INTEGERS or dtype in {"FLOAT", "DOUBLE"} or dtype.startswith("DECIMAL")


def _count(connection: duckdb.DuckDBPyConnection, sql: str) -> int:
    row = connection.execute(sql).fetchone()
    return int(row[0]) if row else 0


def _replacement(step: CleaningStep, column: str, dtype: str, table: str) -> str:
    """The SQL expression that gives a column its new value."""
    if step.operation == "fill_missing":
        if step.method == "value":
            return f"COALESCE({column}, TRY_CAST({_literal(step.value or '')} AS {dtype}))"
        if step.method in {"mean", "median"} and not _is_number(dtype):
            raise CleaningError(f"{column} is not a number, so it has no {step.method}")
        function = {"mean": "AVG", "median": "MEDIAN", "mode": "MODE"}[step.method or "mode"]
        return f"COALESCE({column}, (SELECT CAST({function}({column}) AS {dtype}) FROM {table}))"
    if dtype != "VARCHAR":
        raise CleaningError(f"{column} is not text, so this step does not apply")
    if step.operation == "trim_text":
        return rf"NULLIF(regexp_replace({column}, '^\s+|\s+$', '', 'g'), '')"
    if step.operation == "placeholders_to_missing":
        words = ", ".join(_literal(word) for word in PLACEHOLDERS)
        return f"CASE WHEN lower(trim({column})) IN ({words}) THEN NULL ELSE {column} END"
    if step.operation == "convert_to_number":
        digits = f"regexp_replace({column}, '[^0-9.+-]', '', 'g')"
        # TRY_CAST turns what the pattern lets through but is no number, such as "$", into NULL.
        return (
            f"CASE WHEN regexp_full_match(trim({column}), '{_NUMBER}') "
            f"THEN TRY_CAST({digits} AS DOUBLE) END"
        )
    if step.operation == "convert_to_date":
        shapes = [shape for shape in (step.date_format, *step.other_formats) if shape]
        readings = [f"TRY_STRPTIME(trim({column}), {_literal(shape)})" for shape in shapes]
        parsed = readings[0] if len(readings) == 1 else f"COALESCE({', '.join(readings)})"
        return parsed if any("%H" in s for s in shapes) else f"CAST({parsed} AS DATE)"
    raise CleaningError(f"Unknown step: {step.operation}")


def _apply(connection: duckdb.DuckDBPyConnection, step: CleaningStep) -> int:
    """Rebuild the table `data` with one step applied. Returns how many rows it changed."""
    types = _types(connection, "data")
    rows = _count(connection, "SELECT COUNT(*) FROM data")
    affected = None
    if step.operation == "drop_duplicates":
        everything = ", ".join(quote(name) for name in types)
        # Keeps the first of each and the order of the rows.
        select = (
            f"SELECT * FROM data QUALIFY ROW_NUMBER() OVER "
            f"(PARTITION BY {everything} ORDER BY rowid) = 1 ORDER BY rowid"
        )
    else:
        name = next((n for n in types if n == step.column), None)
        if name is None:
            raise CleaningError(f'The dataset has no column "{step.column}"')
        column, dtype = quote(name), types[name]
        if step.operation == "drop_column":
            if len(types) == 1:
                raise CleaningError("The only column cannot be removed")
            select, affected = f"SELECT * EXCLUDE ({column}) FROM data", rows
        elif step.operation == "drop_missing":
            select = f"SELECT * FROM data WHERE {column} IS NOT NULL ORDER BY rowid"
        elif step.operation == "merge_spellings":
            if dtype != "VARCHAR":
                raise CleaningError(f"{column} is not text, so this step does not apply")
            best = (
                f"(SELECT lower(trim({column})) AS key, MODE({column}) AS best "
                f"FROM data WHERE {column} IS NOT NULL GROUP BY 1)"
            )
            joined = f"FROM data LEFT JOIN {best} AS spelling ON lower(trim({column})) = key"
            affected = _count(connection, f"SELECT COUNT(*) {joined} WHERE {column} != best")
            select = f"SELECT data.* REPLACE (best AS {column}) {joined} ORDER BY data.rowid"
        else:
            new = _replacement(step, column, dtype, "data")
            if step.operation == "fill_missing":
                if step.method == "value" and _count(
                    connection, f"SELECT TRY_CAST({_literal(step.value or '')} AS {dtype}) IS NULL"
                ):
                    raise CleaningError(f'"{step.value}" does not fit {column}, which is {dtype}')
                changed = f"{column} IS NULL AND ({new}) IS NOT NULL"
            elif step.operation.startswith("convert"):
                changed = f"({new}) IS NOT NULL"
            else:
                changed = f"{column} IS DISTINCT FROM ({new})"
            affected = _count(connection, f"SELECT COUNT(*) FROM data WHERE {changed}")
            select = f"SELECT * REPLACE ({new} AS {column}) FROM data ORDER BY rowid"
    connection.execute(f"CREATE TABLE cleaned AS {select}")
    connection.execute("DROP TABLE data")
    connection.execute("ALTER TABLE cleaned RENAME TO data")
    if affected is None:
        affected = rows - _count(connection, "SELECT COUNT(*) FROM data")
    return affected


def _load(source: Path) -> duckdb.DuckDBPyConnection:
    connection = duckdb.connect()
    connection.execute(
        f"CREATE TABLE data AS SELECT * FROM read_parquet({_literal(str(source.resolve()))})"
    )
    return connection


def apply_steps(source: Path, steps: Sequence[CleaningStep], destination: Path) -> list[int]:
    """Write a cleaned copy of `source`. Returns the rows each step changed."""
    with _load(source) as connection:
        try:
            affected = [_apply(connection, step) for step in steps]
            connection.execute(
                f"COPY (SELECT * FROM data ORDER BY rowid) TO "
                f"{_literal(str(destination.resolve()))} (FORMAT PARQUET, COMPRESSION ZSTD)"
            )
        except duckdb.Error as error:
            destination.unlink(missing_ok=True)
            raise CleaningError("The data could not be cleaned this way") from error
    return affected


def describe_step(step: CleaningStep) -> str:
    name = f'"{step.column}"'
    if step.operation == "fill_missing":
        source = f'"{step.value}"' if step.method == "value" else f"the {step.method}"
        source = source.replace("the mode", "the most common value")
        return f"Fill missing values in {name} with {source}"
    if step.operation == "convert_to_date":
        shape = " or ".join(str(item) for item in (step.date_format, *step.other_formats))
        for code, word in (
            ("%Y", "year"),
            ("%m", "month"),
            ("%B", "month name"),
            ("%b", "short month name"),
            ("%d", "day"),
            ("%H", "hour"),
            ("%M", "minute"),
            ("%S", "second"),
        ):
            shape = shape.replace(code, word)
        return f"Turn {name} into dates, read as {shape}"
    return {
        "trim_text": f"Remove extra spaces from {name}",
        "placeholders_to_missing": f'Treat "n/a", "-" and similar in {name} as missing',
        "merge_spellings": f"Give values in {name} that differ only in case one spelling",
        "convert_to_number": f"Turn {name} into numbers",
        "drop_column": f"Remove the column {name}",
        "drop_duplicates": "Remove duplicate rows",
        "drop_missing": f"Remove rows without a {name}",
    }[step.operation]


def _mixed_date_steps(
    connection: duckdb.DuckDBPyConnection, name: str, clean: str
) -> list[CleaningStep]:
    """Steps that read a column with several ways of writing dates.

    There are two if some of its dates could have the day or the month first.
    """

    def run(sql: str) -> QueryResult:
        # `sql` reads the table `dataset`, which is the tidied column here.
        rows = connection.execute(f"WITH dataset AS (SELECT * FROM {clean}) {sql}").fetchall()
        return QueryResult(columns=[], rows=[list(row) for row in rows])

    ways = find_date_ways(run, name)
    known = [way.date_format for way in ways if way.date_format]
    unclear = [way.pattern.strip("YN")[0] for way in ways if way.either]
    readings = [
        [*known, *(f"{first}{sign}{second}{sign}%Y" for sign in unclear)]
        for first, second in ((("%d", "%m"), ("%m", "%d")) if unclear else (("", ""),))
    ]
    allowed = get_args(DateFormat)
    steps = []
    for reading in readings:
        shapes = [shape for shape in reading if shape in allowed]
        if len(shapes) > 1:
            options = {"date_format": shapes[0], "other_formats": tuple(shapes[1:])}
            steps.append(
                CleaningStep.model_validate(
                    {"operation": "convert_to_date", "column": name, **options}
                )
            )
    return steps


def _text_suggestions(
    connection: duckdb.DuckDBPyConnection, name: str, distinct: int
) -> Iterator[tuple[CleaningStep, str, int, bool]]:
    column = quote(name)
    trim = CleaningStep(operation="trim_text", column=name)
    blank = CleaningStep(operation="placeholders_to_missing", column=name)
    tidy = {step: _replacement(step, column, "VARCHAR", "data") for step in (trim, blank)}
    for step, detail in (
        (trim, "Spaces around a value make equal values look different."),
        (blank, "These words stand for no value, and would be counted as one."),
    ):
        changed = f"SELECT COUNT(*) FROM data WHERE {column} IS DISTINCT FROM ({tidy[step]})"
        if count := _count(connection, changed):
            yield step, detail, count, True

    # What the column looks like once those two are applied.
    clean = f"(SELECT {tidy[trim]} AS {column} FROM (SELECT {tidy[blank]} AS {column} FROM data))"
    # Each different value is read once, because reading is slow and most columns repeat theirs.
    connection.execute(
        f"CREATE OR REPLACE TEMP TABLE written AS SELECT {column}, COUNT(*) AS n "
        f"FROM {clean} WHERE {column} IS NOT NULL GROUP BY 1"
    )

    def rows_where(condition: str) -> int:
        return _count(
            connection, f"SELECT COALESCE(SUM(n), 0)::BIGINT FROM written WHERE {condition}"
        )

    filled = rows_where("true")
    if not filled:
        return
    number = CleaningStep(operation="convert_to_number", column=name)
    parsed = rows_where(f"({_replacement(number, column, 'VARCHAR', '')}) IS NOT NULL")
    padded = rows_where(f"regexp_matches({column}, '^0\\d')")
    # Leading zeros mean a code, such as a postcode.
    if parsed >= filled * MIN_PARSED_SHARE and not padded:
        lost = filled - parsed
        detail = "Needed for totals and averages. Currency and percent signs are dropped."
        yield number, detail + _lost(lost), parsed, lost == 0
        return

    def dates_read(step: CleaningStep) -> int:
        expression = _replacement(step, column, "VARCHAR", "")
        # Rejects years such as 24 that the pattern would read as the year 24.
        return rows_where(f"year({expression}) BETWEEN 1000 AND 9999")

    def readings(steps: list[CleaningStep]) -> list[tuple[int, CleaningStep]]:
        """The steps that read the most values, if that is enough of them."""
        counted = [(dates_read(step), step) for step in steps]
        most = max((count for count, _ in counted), default=0)
        return [item for item in counted if item[0] == most >= filled * MIN_PARSED_SHARE]

    # Every way to write a date has a number in it.
    maybe_dates = rows_where(f"regexp_matches({column}, '\\d')") >= filled * MIN_PARSED_SHARE
    shapes = get_args(DateFormat) if maybe_dates else ()
    best = readings(
        [
            CleaningStep(operation="convert_to_date", column=name, date_format=shape)
            for shape in shapes
        ]
    )
    # "%b" and "%B" both read "May", which is no real ambiguity.
    if len({str(step.date_format).replace("%B", "%b") for _, step in best}) == 1:
        best = best[:1]
    if maybe_dates and (not best or best[0][0] < filled):
        mixed = readings(_mixed_date_steps(connection, name, clean))
        if mixed and (not best or mixed[0][0] > best[0][0]):
            best = mixed
    if best:
        for count, step in best:
            detail = "Needed for trends over time."
            if step.other_formats:
                detail += f" The column mixes {len(step.other_formats) + 1} ways of writing dates."
            detail += _lost(filled - count)
            if len(best) > 1:
                detail += " The day and month could be either way round, so pick one."
            yield step, detail, count, len(best) == 1 and count == filled
        return

    if 1 < distinct <= MAX_SPELLING_VALUES:
        merge = CleaningStep(operation="merge_spellings", column=name)
        variants = _count(
            connection,
            f"SELECT COUNT(DISTINCT {column}) - COUNT(DISTINCT lower({column})) FROM {clean}",
        )
        if variants:
            detail = "The most common spelling is kept."
            yield merge, detail, variants, True


def _lost(count: int) -> str:
    return f" {count:,} values cannot be read and become missing." if count else ""


def suggest_steps(path: Path, profile: dict[str, Any]) -> list[CleaningSuggestion]:
    found: list[tuple[CleaningStep, str, int, bool]] = []
    rows = int(profile["row_count"])
    if not rows:
        return []
    checks = profile.get("checks") or {}
    if count := checks.get("duplicate_row_count"):
        step = CleaningStep(operation="drop_duplicates")
        detail = "The first of each is kept. Skip this if repeated rows are real."
        found.append((step, detail, count, False))
    constant = {item["name"] for item in checks.get("constant_columns", [])}
    with _load(path) as connection:
        for column in profile["columns"]:
            name, missing = column["name"], int(column["null_count"])
            drop = CleaningStep(operation="drop_column", column=name)
            if missing == rows:
                found.append((drop, "It has no values.", rows, True))
                continue
            if name in constant and not missing:
                found.append((drop, "Every row has the same value.", rows, False))
            if column["dtype"] == "VARCHAR":
                found += _text_suggestions(connection, name, column.get("distinct_count") or 0)
            if missing:
                share = f"{missing:,} of {rows:,} rows have no value."
                fill = CleaningStep(
                    operation="fill_missing",
                    column=name,
                    method="median" if _is_number(column["dtype"]) else "mode",
                )
                if column["semantic_type"] in {"numeric", "currency", "category", "boolean"}:
                    detail = f"{share} This makes averages look more certain than they are."
                    found.append((fill, detail, missing, False))
                remove = CleaningStep(operation="drop_missing", column=name)
                detail = f"{share} The other columns of these rows are lost too."
                found.append((remove, detail, missing, False))
    found.sort(key=lambda item: ORDER.index(item[0].operation))
    return [
        CleaningSuggestion(
            step=step,
            title=describe_step(step),
            detail=detail,
            affected=affected,
            recommended=recommended,
        )
        for step, detail, affected, recommended in found
    ]
