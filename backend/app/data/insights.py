"""Find what stands out in a dataset, without a model.

Each insight is a plain rule over a query result, so its numbers are exact and its SQL can be
opened, changed and run again. Rules that find nothing worth saying stay silent. If few of them
speak, an overview of the main columns fills the page, marked as such.
"""

import logging
import math
import statistics
from collections.abc import Callable, Iterator, Mapping
from functools import partial
from pathlib import Path
from typing import Any, TypeVar

from app.data.chart_data import build_chart_data
from app.data.query_runner import QueryExecutionError, QueryResult
from app.data.sql_validator import SQLValidationError
from app.data.text_dates import TextDates, read_text_dates
from app.data.timeseries import Aggregate, RunQuery, Series, SeriesError, load_series, quote
from app.data.visualization import visualize
from app.schemas.insights import Insight

logger = logging.getLogger(__name__)
T = TypeVar("T")

MAX_MEASURES = 3
MAX_GROUPINGS = 4
MAX_GROUPS = 25
MAX_INSIGHTS = 10
MIN_ROWS = 10
MIN_GROUP_ROWS = 5
MIN_CORRELATION = 0.5
MIN_STANDARD_ERRORS = 3.0  # High, because many groups are compared.
MIN_TREND_CHANGE = 0.1
MIN_MISSING_PCT = 20.0
SPIKE_SCORE = 4.0
MIN_INSIGHTS = 6  # Below this, an overview is added.
MIN_RATE_ROWS = 20
RATE_CHANCE = 0.01  # How often a difference in rates may be reported by accident.
MAX_TEXT_DATES = 3
HISTOGRAM_BARS = 10
# Averages of these make sense and totals do not.
_NOT_ADDITIVE = {"age", "rate", "ratio", "rating", "score", "percent", "percentage", "pct"}
_NOT_ADDITIVE |= {
    "salary",
    "wage",
    "income",
    "balance",
    "unit",
    "price",
    "temperature",
    "discount",
    "average",
    "avg",
    "mean",
    "margin",
}
_ADDITIVE = {"quantity", "qty", "units", "sales", "count", "total", "volume", "visits", "orders"}
_ADDITIVE |= {"visitors", "signups", "users", "clicks", "views", "downloads"}

Scored = tuple[float, Insight]


def _format(value: float) -> str:
    return f"{value:,.0f}" if abs(value) >= 100 or value == int(value) else f"{value:,.2f}"


def is_additive(column: Mapping[str, Any]) -> bool:
    words = set(column["name"].lower().replace("_", " ").replace("-", " ").split())
    if words & _NOT_ADDITIVE:
        return False
    return column["semantic_type"] == "currency" or bool(words & _ADDITIVE)


def _insight(kind: str, title: str, detail: str, sql: str, result: QueryResult) -> Insight:
    chart = visualize(result)
    return Insight.model_validate(
        {
            "kind": kind,
            "title": title,
            "detail": detail,
            "sql": sql,
            "result": result.model_dump(),
            "chart": chart.model_dump(),
        }
    )


def _group_differences(
    run: RunQuery, measures: list[dict[str, Any]], groupings: list[dict[str, Any]]
) -> Iterator[Scored]:
    """Which group stands out: by share of a total, or by a higher average."""
    for measure in measures:
        best: Scored | None = None
        for grouping in groupings:
            name, by = measure["name"], grouping["name"]
            additive = is_additive(measure)
            alias = f"{'total' if additive else 'average'} {name}"
            sql = (
                f"SELECT {quote(by)}, {'SUM' if additive else 'AVG'}({quote(name)}) AS "
                f"{quote(alias)} FROM dataset WHERE {quote(by)} IS NOT NULL "
                f"AND {quote(name)} IS NOT NULL GROUP BY 1 "
                f"HAVING COUNT(*) >= {MIN_GROUP_ROWS} ORDER BY 2 DESC LIMIT {MAX_GROUPS}"
            )
            result = run(sql)
            values = [float(row[1]) for row in result.rows]
            if len(values) < 2 or values[-1] < 0 or values[0] <= 0:
                continue
            top, label = values[0], result.rows[0][0]
            if additive:
                share = top / sum(values)
                even = 1 / len(values)
                if share < even * 1.4:
                    continue
                title = f"{label} makes up {share:.0%} of {name}"
                detail = (
                    f'{label} has {_format(top)} of {_format(sum(values))} in total "{name}", '
                    f'the most of {len(values)} values of "{by}".'
                )
                strength = share - even
            else:
                low, last = values[-1], result.rows[-1][0]
                if low <= 0 or top / low < 1.2:
                    continue
                counts = dict(
                    run(
                        f"SELECT {quote(by)}, COUNT({quote(name)}) AS n FROM dataset "
                        f"GROUP BY 1 LIMIT {MAX_GROUPS + 1}"
                    ).rows
                )
                error = float(measure["std"]) * math.sqrt(1 / counts[label] + 1 / counts[last])
                if top - low < MIN_STANDARD_ERRORS * error:
                    continue
                title = f"{name} is highest for {by} {label}"
                detail = (
                    f"The average is {_format(top)} for {label} and {_format(low)} for {last}, "
                    f"{top / low:.1f} times as high."
                )
                strength = min(1.0, top / low - 1) * 0.6
            if best is None or strength > best[0]:
                best = (strength, _insight("finding", title, detail, sql, result))
        if best:
            yield best


def _is_flag(column: Mapping[str, Any]) -> bool:
    """A yes or no that is stored as true and false, or as 1 and 0."""
    return bool(column["semantic_type"] == "boolean" and column["dtype"] != "VARCHAR")


def _rate_differences(
    run: RunQuery, flags: list[dict[str, Any]], groupings: list[dict[str, Any]]
) -> Iterator[Scored]:
    """In which group something happens far more often, such as customers who leave."""
    for flag in flags:
        best: Scored | None = None
        for grouping in groupings:
            name, by = flag["name"], grouping["name"]
            if by == name:
                continue
            rate = f"AVG(CAST({quote(name)} AS INTEGER))"
            source = (
                f"FROM dataset WHERE {quote(by)} IS NOT NULL AND {quote(name)} IS NOT NULL "
                f"GROUP BY 1 HAVING COUNT(*) >= {MIN_RATE_ROWS} ORDER BY 2 DESC LIMIT {MAX_GROUPS}"
            )
            rows = run(f"SELECT {quote(by)}, {rate} AS rate, COUNT(*) AS n {source}").rows
            if len(rows) < 2:
                continue
            (top, high, top_rows), (last, low, last_rows) = rows[0], rows[-1]
            both = (high * top_rows + low * last_rows) / (top_rows + last_rows)
            error = math.sqrt(both * (1 - both) * (1 / top_rows + 1 / last_rows))
            # The furthest of many groups are far apart by chance alone, so more groups need more.
            compared = len(rows) * (len(rows) - 1) / 2 * len(groupings)
            needed = statistics.NormalDist().inv_cdf(1 - RATE_CHANCE / compared / 2)
            if error == 0 or (high - low) / error < needed:
                continue
            sql = (
                f"SELECT CAST({quote(by)} AS VARCHAR) AS {quote(by)}, "
                f"ROUND(100 * {rate}, 1) AS {quote(f'{name} %')} {source}"
            )
            detail = (
                f"{name} is {_yes(flag)} in {high:.0%} of the rows for {top} "
                f"and in {low:.0%} for {last}."
            )
            insight = _insight(
                "finding", f"{name} is most common for {by} {top}", detail, sql, run(sql)
            )
            if best is None or high - low > best[0]:
                best = (high - low, insight)
        if best:
            yield best


def _yes(flag: Mapping[str, Any]) -> str:
    return "true" if flag["dtype"] == "BOOLEAN" else "1"


def _trend(series: Series, run: RunQuery) -> Scored | None:
    values = series.values
    if len(values) < 6:
        return None
    third = max(2, len(values) // 3)
    start, end = statistics.fmean(values[:third]), statistics.fmean(values[-third:])
    if start <= 0 or statistics.pstdev(values) == 0:
        return None
    change = end / start - 1
    steadiness = statistics.correlation(range(len(values)), values)
    if abs(change) < MIN_TREND_CHANGE or abs(steadiness) < 0.5:
        return None
    direction = "up" if change > 0 else "down"
    detail = (
        f"The {series.label} per {series.period} averaged {_format(start)} in the first {third} "
        f"{series.period}s and {_format(end)} in the last {third}."
    )
    title = f"{series.label[0].upper()}{series.label[1:]} is trending {direction} {abs(change):.0%}"
    insight = _insight(
        "trend", title, " ".join([detail, *series.notes]), series.sql, run(series.sql)
    )
    return min(1.0, abs(change)) * abs(steadiness), insight


def _spike(series: Series, run: RunQuery) -> Scored | None:
    """The period furthest from its neighbours, measured against the usual distance."""
    values = series.values
    if len(values) < 8 or statistics.median(values) == 0:
        return None
    gaps = []
    for index, value in enumerate(values):
        around = values[max(0, index - 3) : index] + values[index + 1 : index + 4]
        gaps.append(value - statistics.median(around))
    usual = statistics.median(abs(gap) for gap in gaps) * 1.4826
    index = max(range(len(gaps)), key=lambda i: abs(gaps[i]))
    expected = values[index] - gaps[index]
    if (
        usual == 0
        or abs(gaps[index]) / usual < SPIKE_SCORE
        or abs(gaps[index]) < abs(expected) * 0.3
    ):
        return None
    word = "high" if gaps[index] > 0 else "low"
    detail = (
        f"The {series.label} was {_format(values[index])}. "
        f"The {series.period}s around it were typically {_format(expected)}."
    )
    title = f"Unusually {word} {series.label} on {series.dates[index]}"
    if series.period != "day":
        title = f"Unusually {word} {series.label} in the {series.period} of {series.dates[index]}"
    return 0.7, _insight("anomaly", title, detail, series.sql, run(series.sql))


def _outliers(run: RunQuery, checks: Mapping[str, Any]) -> Iterator[Scored]:
    found = sorted(checks.get("outlier_columns", []), key=lambda item: item["outlier_pct"])
    for item in found[:2]:
        # A large share of "outliers" only says that the column is skewed.
        if item["outlier_pct"] > 5:
            continue
        name, count = item["name"], item["outlier_count"]
        sql = (
            f"SELECT * FROM dataset WHERE {quote(name)} < {item['lower_fence']} "
            f"OR {quote(name)} > {item['upper_fence']} ORDER BY {quote(name)} DESC LIMIT 100"
        )
        detail = (
            f"Most values lie between {_format(item['lower_fence'])} and "
            f"{_format(item['upper_fence'])}. {item['high_count']:,} are above and "
            f"{item['low_count']:,} below. Check whether they are real."
        )
        title = f"{count:,} unusual {'value' if count == 1 else 'values'} in {name}"
        yield 0.35, _insight("anomaly", title, detail, sql, run(sql))


def _correlations(run: RunQuery, path: Path, ids: set[str]) -> Iterator[Scored]:
    _, correlation, _ = build_chart_data(path, ids)
    if correlation is None:
        return
    names = correlation.columns
    pairs = [
        (value, names[i], names[j])
        for i, row in enumerate(correlation.matrix)
        for j, value in enumerate(row)
        if j > i and value is not None and abs(value) >= MIN_CORRELATION
    ]
    for value, left, right in sorted(pairs, key=lambda pair: -abs(pair[0]))[:2]:
        sql = (
            f"SELECT {quote(left)}, {quote(right)} FROM dataset WHERE {quote(left)} IS NOT NULL "
            f"AND {quote(right)} IS NOT NULL LIMIT 500"
        )
        strength = "strongly" if abs(value) >= 0.7 else "moderately"
        way = "rise together" if value > 0 else "move in opposite directions"
        detail = (
            f"Their correlation is {value:.2f} on a scale from -1 to 1. "
            "This does not show that one causes the other."
        )
        title = f"{left} and {right} {strength} {way}"
        yield abs(value) * 0.6, _insight("correlation", title, detail, sql, run(sql))


def _missing(run: RunQuery, columns: list[dict[str, Any]], rows: int) -> Iterator[Scored]:
    gaps = [c for c in columns if c["null_pct"] >= MIN_MISSING_PCT]
    for column in sorted(gaps, key=lambda c: -c["null_pct"])[:2]:
        name = column["name"]
        sql = f"SELECT COUNT(*) - COUNT({quote(name)}) AS missing, COUNT(*) AS rows FROM dataset"
        detail = (
            f"{column['null_count']:,} of {rows:,} rows have no value. "
            "Figures that use this column leave them out."
        )
        title = f"{name} is missing in {column['null_pct']:.0f}% of rows"
        yield column["null_pct"] / 200, _insight("quality", title, detail, sql, run(sql))


def _mixed_dates(run: RunQuery, dates: Mapping[str, TextDates]) -> Iterator[Scored]:
    for name, found in dates.items():
        if len(found.ways) < 2:
            continue
        ways = ", ".join(f"{way.count:,} as {way.describe()}" for way in found.ways[:4])
        detail = (
            f"Its dates are written in different ways: {ways}. The column is stored as text, so sorting it or grouping "
            "it by month gives wrong results. The Prepare tab can turn it into real dates."
        )
        if found.unread:
            detail += f" {found.unread:,} dates are unclear and left out here."
        title = f"{name} is written in {len(found.ways)} different ways"
        yield 0.5, _insight("quality", title, detail, found.sql, run(found.sql))


def _step(low: float, high: float) -> float:
    """A round width that splits the range into about ten bars."""
    rough = (high - low) / HISTOGRAM_BARS
    size = 10.0 ** math.floor(math.log10(rough))
    return next(size * factor for factor in (1, 2, 5, 10) if size * factor >= rough)


def _spread(run: RunQuery, column: Mapping[str, Any]) -> Insight | None:
    low, high = column.get("min"), column.get("max")
    quarters = [column.get(key) for key in ("q25", "median", "q75")]
    if any(not isinstance(v, int | float) or not math.isfinite(v) for v in (low, high, *quarters)):
        return None
    if high <= low:  # type: ignore[operator]
        return None
    name, step = column["name"], _step(low, high)  # type: ignore[arg-type]
    if "INT" in column["dtype"]:
        step = max(step, 1.0)
    whole = step >= 1
    width = str(int(step)) if whole else repr(step)
    start = f"FLOOR({quote(name)} / {width}) * {width}"
    start = f"TRY_CAST({start} AS BIGINT)" if whole else f"ROUND({start}, 9)"
    label = f"{name} from"
    sql = (
        f"SELECT CAST({start} AS VARCHAR) AS {quote(label)}, COUNT(*) AS number_of_rows "
        f"FROM dataset WHERE {quote(name)} IS NOT NULL GROUP BY 1 ORDER BY MIN({quote(name)})"
    )
    first, middle, third = (_format(float(v)) for v in quarters)  # type: ignore[arg-type]
    detail = (
        f"The middle value is {middle}. The lowest is {_format(float(low))} and the highest "  # type: ignore[arg-type]
        f"{_format(float(high))}."  # type: ignore[arg-type]
    )
    if step != 1:
        detail += f" Each bar covers a range of {step:,g}."
    title = f"Half of the {name} values are between {first} and {third}"
    return _insight("overview", title, detail, sql, run(sql))


def _make_up(run: RunQuery, column: Mapping[str, Any], rows: int) -> Insight | None:
    """How often each value of a category occurs."""
    name = column["name"]
    sql = (
        f"SELECT CAST({quote(name)} AS VARCHAR) AS {quote(name)}, COUNT(*) AS number_of_rows "
        f"FROM dataset WHERE {quote(name)} IS NOT NULL GROUP BY 1 ORDER BY 2 DESC, 1"
    )
    result = run(sql)
    if len(result.rows) < 2:
        return None
    filled = sum(row[1] for row in result.rows)
    (top, most), (last, least) = result.rows[0], result.rows[-1]
    detail = f"{top} has {most:,} rows and {last} has {least:,}, the fewest."
    if most == least:
        detail = f"Each value has {most:,} rows."
    if filled < rows:
        detail += f" {rows - filled:,} rows have no {name}."
    if _is_flag(column):
        share = sum(n for value, n in result.rows if value in {"1", "true"}) / filled
        title = f"{name} is {_yes(column)} in {share:.0%} of rows"
    elif most / filled < 1.4 / len(result.rows):
        title = f"Rows are spread fairly evenly over {len(result.rows)} values of {name}"
    else:
        title = f"{top} is the most common {name}, with {most / filled:.0%} of rows"
    return _insight("overview", title, detail, sql, result)


def _period(run: RunQuery, series: Series) -> Insight | None:
    if len(series.values) < 2:
        return None
    title = f"Rows per {series.period}, {series.dates[0]:%B %Y} to {series.dates[-1]:%B %Y}"
    usual = statistics.fmean(series.values)
    shown = f"{usual:,.0f}" if usual >= 10 else f"{usual:.1f}"
    detail = f"There are {shown} rows per {series.period} on average."
    return _insight(
        "overview", title, " ".join([detail, *series.notes]), series.sql, run(series.sql)
    )


def find_insights(path: Path, profile: Mapping[str, Any], run: RunQuery) -> list[Insight]:
    """The strongest insights first. `run` must refuse unsafe SQL and limit the result."""
    rows = int(profile["row_count"])
    if rows < MIN_ROWS:
        return []
    columns: list[dict[str, Any]] = profile["columns"]
    checks = profile.get("checks") or {}
    numeric = [
        c
        for c in columns
        if c["semantic_type"] in {"numeric", "currency"}
        and c.get("mean") is not None
        and c.get("std")
    ]
    measures = sorted(numeric, key=lambda c: (c["semantic_type"] != "currency", not is_additive(c)))
    measures = measures[:MAX_MEASURES]
    groupings = [
        c
        for c in columns
        if c["semantic_type"] in {"category", "boolean"}
        and 2 <= (c.get("distinct_count") or 0) <= MAX_GROUPS
    ][:MAX_GROUPINGS]
    flags = [c for c in columns if _is_flag(c) and c.get("distinct_count") == 2]
    timed: str | None = next(
        (
            c["name"]
            for c in columns
            if c["semantic_type"] == "datetime" and c["dtype"].startswith(("DATE", "TIMESTAMP"))
        ),
        None,
    )
    ids = {c["name"] for c in columns if c["semantic_type"] == "id"}

    def attempt(rule: Callable[[], T]) -> T | None:
        """One rule that does not suit the data must not hide the others."""
        try:
            return rule()
        except (QueryExecutionError, SQLValidationError, SeriesError):
            logger.warning("Insight rule failed", exc_info=True)
            return None

    text_dates: dict[str, TextDates] = {}
    for column in columns:
        is_text = column["semantic_type"] == "datetime" and column["dtype"] == "VARCHAR"
        if is_text and len(text_dates) < MAX_TEXT_DATES:
            read = attempt(partial(read_text_dates, run, column["name"]))
            if read:
                text_dates[column["name"]] = read
    day_sql: str | None = None
    if timed is None:
        timed = next((name for name, read in text_dates.items() if read.usable), None)
        day_sql = text_dates[timed].expression if timed else None

    def series_of(name: str | None, aggregate: Aggregate) -> Series:
        assert timed is not None
        series = load_series(run, timed, name, aggregate, day_sql=day_sql)
        if day_sql and (unread := text_dates[timed].unread):
            series.notes.append(f"{unread:,} rows with an unclear {timed} are left out.")
        return series

    def over_time() -> Iterator[Scored]:
        if timed is None:
            return
        targets: list[tuple[str | None, Aggregate]] = [
            (m["name"], "sum" if is_additive(m) else "avg") for m in measures[:2]
        ]
        for name, aggregate in [*targets, (None, "count")]:
            series = series_of(name, aggregate)
            for item in (_trend(series, run), _spike(series, run)):
                if item:
                    yield item

    rules: list[Callable[[], Iterator[Scored]]] = [
        lambda: _group_differences(run, measures, groupings),
        lambda: _rate_differences(run, flags, groupings),
        over_time,
        lambda: _outliers(run, checks),
        lambda: _correlations(run, path, ids),
        lambda: _missing(run, columns, rows),
        lambda: _mixed_dates(run, text_dates),
    ]
    scored: list[Scored] = []
    for rule in rules:
        scored.extend(attempt(lambda rule=rule: list(rule())) or [])  # type: ignore[misc]
    scored.sort(key=lambda item: -item[0])
    found = [insight for _, insight in scored[:MAX_INSIGHTS]]

    overview: list[Callable[[], Insight | None]] = []
    if timed is not None:
        overview.append(lambda: _period(run, series_of(None, "count")))
    overview += [partial(_spread, run, column) for column in measures[:2]]
    overview += [partial(_make_up, run, column, rows) for column in flags[:1]]
    named = [column for column in groupings if not _is_flag(column)]
    overview += [partial(_make_up, run, column, rows) for column in named]
    for describe in overview:
        if len(found) >= MIN_INSIGHTS:
            break
        if insight := attempt(describe):
            found.append(insight)
    return found
