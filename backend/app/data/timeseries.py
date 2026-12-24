"""Turn a date column and a measure into an evenly spaced series."""

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Literal

from app.data.query_runner import DEFAULT_MAX_ROWS, QueryResult

Period = Literal["day", "week", "month", "quarter", "year"]
Aggregate = Literal["sum", "avg", "count"]
RunQuery = Callable[[str], QueryResult]

# How much of the last period may be missing before it counts as unfinished.
_SLACK_DAYS: dict[Period, int] = {"day": 0, "week": 2, "month": 3, "quarter": 7, "year": 21}


class SeriesError(ValueError):
    """The column cannot be used as a time series. The message is for the user."""


@dataclass
class Series:
    period: Period
    dates: list[date]
    values: list[float]
    sql: str
    label: str
    notes: list[str] = field(default_factory=list)


def quote(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def choose_period(low: date, high: date) -> Period:
    days = (high - low).days
    if days <= 120:
        return "day"
    if days <= 240:
        return "week"
    return "month" if days <= 15 * 366 else "year"


def next_period(day: date, period: Period, steps: int = 1) -> date:
    if period == "day":
        return day + timedelta(days=steps)
    if period == "week":
        return day + timedelta(weeks=steps)
    months = {"month": 1, "quarter": 3, "year": 12}[period] * steps
    index = day.year * 12 + day.month - 1 + months
    return date(index // 12, index % 12 + 1, 1)


def _as_date(value: object) -> date:
    return datetime.fromisoformat(str(value)).date()


def load_series(
    run: RunQuery,
    date_column: str,
    value_column: str | None = None,
    aggregate: Aggregate = "sum",
    period: Period | None = None,
    day_sql: str | None = None,
) -> Series:
    """Group by period, drop an unfinished last period and fill the gaps.

    Without a value column the rows are counted. Only the latest periods are kept if there are
    more than a query may return. `day_sql` reads the date if the column holds text.
    """
    day = day_sql or quote(date_column)
    row = run(
        f"SELECT MIN({day}) AS low, MAX({day}) AS high, "
        f"COUNT(DISTINCT CAST({day} AS DATE)) AS days FROM dataset"
    ).rows[0]
    if row[0] is None:
        raise SeriesError(f'"{date_column}" has no dates')
    low, high, distinct_days = _as_date(row[0]), _as_date(row[1]), int(row[2])
    period = period or choose_period(low, high)

    if value_column is None or aggregate == "count":
        measure, label = "COUNT(*)", "number of rows"
    else:
        measure = f"{aggregate.upper()}({quote(value_column)})"
        label = f"{'average' if aggregate == 'avg' else 'total'} {value_column}"
    sql = (
        f"SELECT CAST(DATE_TRUNC('{period}', {day}) AS DATE) AS period, "
        f"{measure} AS {quote(label)} FROM dataset WHERE {day} IS NOT NULL "
        f"GROUP BY 1 ORDER BY 1 DESC LIMIT {DEFAULT_MAX_ROWS}"
    )
    known = {_as_date(start): value for start, value in run(sql).rows}
    first, last = min(known), max(known)
    notes: list[str] = []

    # Data with one date per period, such as month starts, has no unfinished periods.
    ends = next_period(last, period) - timedelta(days=1)
    if distinct_days > len(known) and (ends - high).days > _SLACK_DAYS[period] and len(known) > 1:
        del known[last]
        last = max(known)
        notes.append(f"The latest {period} is not counted, because its data ends on {high}.")

    dates: list[date] = []
    values: list[float] = []
    filled = 0
    current = first
    while current <= last:
        value = known.get(current)
        if value is None:
            filled += 1
            value = values[-1] if values and aggregate == "avg" and value_column else 0.0
        dates.append(current)
        values.append(float(value))
        current = next_period(current, period)
    if filled:
        how = "repeat the value before" if aggregate == "avg" and value_column else "count as 0"
        notes.append(f"{filled} {period}s without data {how}.")
    return Series(period, dates, values, sql, label, notes)
