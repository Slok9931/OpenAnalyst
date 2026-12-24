"""Forecast a time series with the simple method that would have worked best so far.

Each method is tried on the past: it forecasts periods whose real values are known, and its
errors there choose the method and set the width of the range around the forecast.
"""

import math
from collections.abc import Callable, Sequence
from typing import Any

import numpy as np

from app.data.stat_tests import AnalysisError
from app.data.timeseries import Period, Series, next_period
from app.data.visualization import Visualization
from app.schemas.analysis import ForecastPoint, ForecastResponse

MIN_POINTS = 8
MAX_TRIALS = 6
MAX_POINTS_USED = 500
RANGE_SCORE = 1.2816  # 80% of a normal distribution.
# A more complex method must beat a simpler one by this much.
MIN_IMPROVEMENT = 0.05
SEASONS: dict[Period, int] = {"day": 7, "week": 52, "month": 12, "quarter": 4}

Values = Sequence[float]
Method = Callable[[Values, int], list[float]]


def _last_value(values: Values, steps: int) -> list[float]:
    return [values[-1]] * steps


def _average(values: Values, steps: int) -> list[float]:
    return [float(np.mean(values))] * steps


def _trend(values: Values, steps: int) -> list[float]:
    slope, start = np.polyfit(np.arange(len(values)), values, 1)
    return [float(start + slope * (len(values) + step)) for step in range(steps)]


def _smoothed(values: Values, steps: int) -> list[float]:
    """Holt's method with a fading trend. The weights are the ones that fit the past best."""
    best: tuple[float, float, float, float] | None = None
    for alpha in (0.1, 0.3, 0.5, 0.8):
        for beta in (0.0, 0.1, 0.3):
            level, slope, error = values[0], values[1] - values[0], 0.0
            for value in values[1:]:
                guess = level + 0.9 * slope
                error += (value - guess) ** 2
                new = guess + alpha * (value - guess)
                slope = 0.9 * slope + beta * (new - level - 0.9 * slope)
                level = new
            if best is None or error < best[0]:
                best = (error, level, slope, 0.9)
    assert best is not None
    _, level, slope, damping = best
    result, reach = [], 0.0
    for step in range(1, steps + 1):
        reach += damping**step
        result.append(level + slope * reach)
    return result


def _seasonal(season: int) -> Method:
    def forecast(values: Values, steps: int) -> list[float]:
        return [values[len(values) - season + step % season] for step in range(steps)]

    return forecast


def _seasonal_trend(season: int) -> Method:
    def forecast(values: Values, steps: int) -> list[float]:
        """A straight line plus the usual distance from it at this point of the season."""
        count = len(values)
        time = np.arange(count + steps)
        shape = np.zeros((count + steps, season + 1))
        shape[np.arange(count + steps), time % season] = 1
        shape[:, season] = time
        weights, *_ = np.linalg.lstsq(shape[:count], np.asarray(values), rcond=None)
        return [float(value) for value in shape[count:] @ weights]

    return forecast


def _methods(period: Period, points: int) -> list[tuple[str, Method, int]]:
    """Name, function and the fewest points it needs. Simplest first."""
    found: list[tuple[str, Method, int]] = [
        ("the last value repeated", _last_value, 1),
        ("the average so far", _average, 2),
        ("a straight-line trend", _trend, 4),
        ("a smoothed trend", _smoothed, 4),
    ]
    season = SEASONS.get(period)
    if season and points >= season * 2 + 2:
        found += [
            (f"the same {period} one season earlier", _seasonal(season), season),
            ("a trend with a seasonal pattern", _seasonal_trend(season), season * 2),
        ]
    return found


def _trial_errors(method: Method, needed: int, values: Values, steps: int) -> np.ndarray | None:
    """Errors on known periods, one row per trial. None if the history is too short."""
    ends = [len(values) - steps - trial for trial in range(MAX_TRIALS)]
    ends = [end for end in ends if end >= max(needed, 4)]
    if not ends:
        return None
    return np.array(
        [np.subtract(method(values[:end], steps), values[end : end + steps]) for end in ends]
    )


def _chart(series: Series, points: list[ForecastPoint], horizon: int) -> Visualization:
    shown = max(24, horizon * 4)
    dates = [str(day) for day in series.dates][-shown:]
    last = [dates[-1], series.values[-1]]
    history = [[day, value] for day, value in zip(dates, series.values[-shown:], strict=True)]

    def line(name: str, data: list[Any], style: str) -> dict[str, Any]:
        look = {"type": style, "width": 2 if style == "solid" else 1}
        return {"type": "line", "name": name, "data": data, "lineStyle": look, "symbolSize": 4}

    option = {
        "grid": {"left": 24, "right": 24, "top": 44, "bottom": 32, "containLabel": True},
        "tooltip": {"trigger": "axis"},
        "legend": {"top": 0},
        "xAxis": {"type": "time"},
        "yAxis": {"type": "value", "name": series.label, "scale": True},
        "series": [
            line("actual", history, "solid"),
            line("forecast", [last, *([p.date, p.value] for p in points)], "solid"),
            line("low", [last, *([p.date, p.low] for p in points)], "dashed"),
            line("high", [last, *([p.date, p.high] for p in points)], "dashed"),
        ],
    }
    return Visualization(kind="line", option=option)


def _number(value: float) -> str:
    return f"{value:,.0f}" if abs(value) >= 100 else f"{value:,.4g}"


def forecast_series(series: Series, horizon: int) -> ForecastResponse:
    values = series.values[-MAX_POINTS_USED:]
    count = len(values)
    if count < MIN_POINTS:
        raise AnalysisError(
            f"A forecast needs at least {MIN_POINTS} {series.period}s of data, and there are "
            f"{count}. Try a shorter period."
        )
    notes = list(series.notes)
    if horizon > count // 2:
        horizon = count // 2
        notes.append(f"Shortened to {horizon} {series.period}s, because the history is short.")

    steps = max(1, min(horizon, count // 4))
    chosen: tuple[str, Method, np.ndarray, float] | None = None
    baseline = 0.0
    for name, method, needed in _methods(series.period, count):
        errors = _trial_errors(method, needed, values, steps)
        if errors is None:
            continue
        typical = float(np.mean(np.abs(errors)))
        if chosen is None:
            baseline = typical
        if chosen is None or typical < chosen[3] * (1 - MIN_IMPROVEMENT):
            chosen = (name, method, errors, typical)
    assert chosen is not None  # The first method always has enough data.
    name, method, errors, typical = chosen

    # How far off it was each number of steps ahead. The range never narrows with time.
    spread = np.maximum.accumulate(np.sqrt(np.mean(errors**2, axis=0)))
    day, floor = series.dates[-1], 0.0 if min(values) >= 0 else -math.inf
    points = []
    for step, raw in enumerate(method(values, horizon), start=1):
        known = float(spread[min(step, steps) - 1])
        width = RANGE_SCORE * known * math.sqrt(max(1.0, step / steps))
        value = max(floor, raw)
        points.append(
            ForecastPoint(
                date=str(next_period(day, series.period, step)),
                value=round(value, 4),
                low=round(max(floor, raw - width), 4),
                high=round(max(floor, raw + width), 4),
            )
        )

    end = points[-1]
    average = float(np.mean(np.abs(values)))
    share = f", about {typical / average:.0%} of the average" if average else ""
    summary = (
        f"The {series.label} per {series.period} is forecast at {_number(end.value)} for the "
        f"{series.period} of {end.date}, most likely between {_number(end.low)} and "
        f"{_number(end.high)}. The forecast uses {name}. On past data it was off by "
        f"{_number(typical)} on average{share}."
    )
    if name == "the last value repeated":
        notes.insert(0, "No method did better than repeating the last value, so expect little.")
    elif baseline:
        notes.insert(
            0, f"That is {1 - typical / baseline:.0%} closer than repeating the last value."
        )
    notes.append("It assumes that the past pattern goes on, and knows nothing of future events.")
    notes.append("The range should hold about 8 times in 10.")
    return ForecastResponse(
        label=series.label,
        period=series.period,
        method=name,
        history=[(str(d), v) for d, v in zip(series.dates, series.values, strict=True)],
        forecast=points,
        typical_error=typical,
        summary=summary,
        notes=notes,
        sql=series.sql,
        chart=_chart(series, points, horizon),
    )
