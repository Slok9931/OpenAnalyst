"""Pick a statistical test for two columns, run it and say what it means.

DuckDB reduces the data to counts, means and spreads. Only the last step, from a statistic to a
probability, uses scipy.
"""

import math
from collections.abc import Mapping
from typing import Any, Literal

from scipy import stats  # type: ignore[import-untyped]

from app.data.query_runner import QueryResult
from app.data.timeseries import RunQuery, quote
from app.data.visualization import column_kind, visualize
from app.schemas.analysis import TestResponse

SIGNIFICANCE = 0.05
MAX_GROUPS = 20
SMALL_GROUP = 20
MIN_EXPECTED = 5
EffectLabel = Literal["negligible", "small", "medium", "large"]


class AnalysisError(ValueError):
    """The columns do not suit this analysis. The message is for the user."""


def kind_of(column: Mapping[str, Any]) -> Literal["number", "group"]:
    numeric = column_kind("", column["dtype"]) == "number"
    if numeric and column["semantic_type"] in {"numeric", "currency"}:
        return "number"
    if column["semantic_type"] in {"category", "boolean"} or numeric:
        return "group"
    raise AnalysisError(
        f'"{column["name"]}" is neither a number nor a category, so it cannot be tested'
    )


def _effect(size: float, small: float, medium: float, large: float) -> EffectLabel:
    size = abs(size)
    if size < small:
        return "negligible"
    return "small" if size < medium else "medium" if size < large else "large"


def _p_text(p: float) -> str:
    return "p < 0.001" if p < 0.001 else f"p = {p:.3f}"


def _chance(p: float, what: str) -> str:
    """What the p-value says, in words."""
    if p < SIGNIFICANCE:
        odds = "fewer than 1 in 1,000" if p < 0.001 else f"about {max(1, round(p * 1000))} in 1,000"
        return (
            f"{what} is unlikely to be chance ({_p_text(p)}): if there were none, {odds} samples "
            "like this one would show one as large."
        )
    return (
        f"{what} could easily be chance ({_p_text(p)}). "
        "This does not prove that there is none, only that this data does not show it."
    )


def _number(value: float) -> str:
    return f"{value:,.0f}" if abs(value) >= 1000 else f"{value:,.4g}"


def _finite(*values: float | None) -> bool:
    return all(value is not None and math.isfinite(value) for value in values)


def _compare_groups(run: RunQuery, value: str, group: str) -> TestResponse:
    sql = (
        f"SELECT {quote(group)}, AVG({quote(value)}) AS {quote(f'average {value}')}, "
        f"STDDEV_SAMP({quote(value)}) AS spread, COUNT({quote(value)}) AS rows FROM dataset "
        f"WHERE {quote(group)} IS NOT NULL AND {quote(value)} IS NOT NULL "
        f"GROUP BY 1 HAVING COUNT({quote(value)}) > 1 ORDER BY 2 DESC LIMIT {MAX_GROUPS + 1}"
    )
    result = run(sql)
    rows = result.rows
    if len(rows) < 2:
        raise AnalysisError(f'"{group}" needs at least two groups with two or more values')
    if len(rows) > MAX_GROUPS:
        raise AnalysisError(f'"{group}" has more than {MAX_GROUPS} groups, too many to compare')
    if not all(_finite(row[1], row[2]) for row in rows):
        raise AnalysisError(f'"{value}" has values that are not finite numbers')
    means, spreads, sizes = ([row[i] for row in rows] for i in (1, 2, 3))
    if not any(spreads):
        raise AnalysisError(f'"{value}" does not vary within the groups, so no test is needed')

    warnings = []
    if min(sizes) < SMALL_GROUP:
        warnings.append(
            f"The smallest group has {min(sizes)} rows. With few rows the result is less certain."
        )
    top, bottom = rows[0][0], rows[-1][0]
    total = sum(sizes)
    within = sum((n - 1) * s**2 for n, s in zip(sizes, spreads, strict=True))
    if len(rows) == 2:
        found = stats.ttest_ind_from_stats(
            means[0], spreads[0], sizes[0], means[1], spreads[1], sizes[1], equal_var=False
        )
        statistic, p = float(found.statistic), float(found.pvalue)
        size = (means[0] - means[1]) / math.sqrt(within / (total - 2))
        test, name, effect = "welch_t", "Welch's t-test", "Cohen's d"
        label = _effect(size, 0.2, 0.5, 0.8)
        what = "The difference"
    else:
        overall = sum(n * m for n, m in zip(sizes, means, strict=True)) / total
        between = sum(n * (m - overall) ** 2 for n, m in zip(sizes, means, strict=True))
        freedom = (len(rows) - 1, total - len(rows))
        statistic = (between / freedom[0]) / (within / freedom[1])
        p = float(stats.f.sf(statistic, *freedom))
        size = between / (between + within)
        test, name, effect = "anova", "One-way ANOVA", "eta squared"
        label = _effect(size, 0.01, 0.06, 0.14)
        what = "The difference between the groups"
        if min(spreads) == 0 or max(spreads) / min(spreads) > 2:
            warnings.append(
                "The groups vary by very different amounts, which this test assumes they do not."
            )
        if p < SIGNIFICANCE:
            warnings.append("The test says that some groups differ, not which ones.")
    summary = (
        f'The average "{value}" is highest for {top} ({_number(means[0])}) and lowest for '
        f"{bottom} ({_number(means[-1])}). {_chance(p, what)} Its size is {label}."
    )
    shown = QueryResult(columns=result.columns[:2], rows=[row[:2] for row in rows])
    return _response(
        test, name, f'Does "{value}" differ by "{group}"?', statistic, p, effect, size, label,
        summary, warnings, sql, result, shown,
    )  # fmt: skip


def _compare_numbers(run: RunQuery, a: str, b: str) -> TestResponse:
    both = f"{quote(a)} IS NOT NULL AND {quote(b)} IS NOT NULL"
    sql = (
        f"SELECT CORR({quote(a)}, {quote(b)}) AS correlation, COUNT(*) AS rows "
        f"FROM dataset WHERE {both}"
    )
    result = run(sql)
    r, count = result.rows[0]
    if count < 3 or not _finite(r):
        raise AnalysisError("Both columns need at least three rows with different, finite values")
    r = max(-1.0, min(1.0, r))
    statistic = math.inf if abs(r) == 1 else r * math.sqrt((count - 2) / (1 - r**2))
    p = float(2 * stats.t.sf(abs(statistic), count - 2))
    label = _effect(r, 0.1, 0.3, 0.5)
    way = "tends to rise" if r > 0 else "tends to fall"
    warnings = ["A relationship does not show that one causes the other."]
    warnings.append("Only straight-line relationships are measured. Look at the chart for others.")
    if count < SMALL_GROUP:
        warnings.append(f"Only {count} rows have both values, so the result is less certain.")
    summary = (
        f'When "{a}" rises, "{b}" {way} (r = {r:.2f}). '
        f"{_chance(p, 'The relationship')} Its strength is {label}."
    )
    points = run(f"SELECT {quote(a)}, {quote(b)} FROM dataset WHERE {both} LIMIT 500")
    return _response(
        "pearson", "Pearson correlation", f'Do "{a}" and "{b}" move together?',
        min(statistic, 1e9) if statistic > 0 else max(statistic, -1e9), p, "r", r, label,
        summary, warnings, sql, result, points,
    )  # fmt: skip


def _compare_categories(run: RunQuery, a: str, b: str) -> TestResponse:
    sql = (
        f"SELECT {quote(a)}, {quote(b)}, COUNT(*) AS rows FROM dataset "
        f"WHERE {quote(a)} IS NOT NULL AND {quote(b)} IS NOT NULL "
        f"GROUP BY 1, 2 ORDER BY 1, 2 LIMIT {MAX_GROUPS * MAX_GROUPS + 1}"
    )
    result = run(sql)
    left = list(dict.fromkeys(row[0] for row in result.rows))
    right = list(dict.fromkeys(row[1] for row in result.rows))
    if max(len(left), len(right)) > MAX_GROUPS:
        raise AnalysisError(f"A column has more than {MAX_GROUPS} groups, too many to compare")
    if min(len(left), len(right)) < 2:
        raise AnalysisError("Both columns need at least two different values")
    counts = {(row[0], row[1]): row[2] for row in result.rows}
    table = [[counts.get((x, y), 0) for y in right] for x in left]
    found = stats.chi2_contingency(table, correction=False)
    statistic, p = float(found.statistic), float(found.pvalue)
    total = sum(counts.values())
    size = math.sqrt(statistic / (total * (min(len(left), len(right)) - 1)))
    label = _effect(size, 0.1, 0.3, 0.5)
    warnings = []
    if float(found.expected_freq.min()) < MIN_EXPECTED:
        warnings.append(
            "Some combinations are rare, so the result is less certain. "
            "Merging small groups would help."
        )
    # The combination that differs most from what independence would give.
    x, y = max(
        ((i, j) for i in range(len(left)) for j in range(len(right))),
        key=lambda ij: abs(table[ij[0]][ij[1]] - float(found.expected_freq[ij[0]][ij[1]])),
    )
    expected = float(found.expected_freq[x][y])
    more = "more" if table[x][y] > expected else "less"
    summary = (
        f'"{a}" {left[x]} with "{b}" {right[y]} occurs {more} often than expected: '
        f"{table[x][y]:,} rows, against about {expected:,.0f} if the two were unrelated. "
        f"{_chance(p, 'The relationship')} Its strength is {label}."
    )
    return _response(
        "chi_square", "Chi-square test", f'Is "{a}" related to "{b}"?', statistic, p,
        "Cramér's V", size, label, summary, warnings, sql, result, None,
    )  # fmt: skip


def _response(
    test: str, test_name: str, question: str, statistic: float, p_value: float, effect_name: str,
    effect_size: float, effect_label: str, summary: str, warnings: list[str], sql: str,
    result: QueryResult, charted: QueryResult | None,
) -> TestResponse:  # fmt: skip
    if p_value < SIGNIFICANCE and effect_label == "negligible":
        tiny = "The effect is real but tiny. With many rows, even such differences pass a test."
        warnings = [tiny, *warnings]
    return TestResponse.model_validate(
        {
            "test": test,
            "test_name": test_name,
            "question": question,
            "statistic": statistic,
            "p_value": p_value,
            "significant": p_value < SIGNIFICANCE,
            "effect_name": effect_name,
            "effect_size": effect_size,
            "effect_label": effect_label,
            "summary": summary,
            "warnings": warnings,
            "sql": sql,
            "result": result.model_dump(),
            "chart": visualize(charted or result).model_dump(),
        }
    )


def find_column(profile: Mapping[str, Any], name: str) -> dict[str, Any]:
    for column in profile["columns"]:
        if column["name"] == name:
            return dict(column)
    raise AnalysisError(f'The dataset has no column "{name}"')


def run_test(run: RunQuery, profile: Mapping[str, Any], a: str, b: str) -> TestResponse:
    if a == b:
        raise AnalysisError("Pick two different columns")
    kinds = kind_of(find_column(profile, a)), kind_of(find_column(profile, b))
    if kinds == ("number", "number"):
        return _compare_numbers(run, a, b)
    if kinds == ("group", "group"):
        return _compare_categories(run, a, b)
    return _compare_groups(run, *((a, b) if kinds[0] == "number" else (b, a)))
