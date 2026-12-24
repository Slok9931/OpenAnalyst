"""Draw a chart option as a static SVG, for files that must work without JavaScript.

Covers the charts this app builds itself: bars, lines and scatter plots. Anything else, such as
a custom chart from Python analysis, returns None and the caller shows the table alone.
"""

import math
import re
from datetime import UTC, datetime
from html import escape
from typing import Any

WIDTH = 720
HEIGHT = 320
BAR_HEIGHT = 26
MAX_LABEL_CHARS = 24
COLORS = ("#3d7ab5", "#c9772e", "#7a8496", "#a9b4c2")
_NOT_XML = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")


def svg_text(value: object) -> str:
    """Escape a value for HTML or XML, without the characters XML forbids."""
    return escape(_NOT_XML.sub("", str(value)))


def _short(value: object) -> str:
    text = str(value)
    return text if len(text) <= MAX_LABEL_CHARS else text[: MAX_LABEL_CHARS - 1] + "…"


def _number(value: float) -> str:
    size = abs(value)
    for limit, suffix in ((1e9, "B"), (1e6, "M"), (1e4, "k")):
        if size >= limit:
            divisor = 1e3 if suffix == "k" else limit
            return f"{value / divisor:.4g}{suffix}"
    return f"{value:.4g}"


def _ticks(low: float, high: float, count: int = 5) -> list[float]:
    """Round values that cover low..high."""
    if low == high:
        low, high = min(low, 0.0), max(high, 0.0)
        if low == high:
            high = 1.0
    rough = (high - low) / count
    power = 10.0 ** math.floor(math.log10(rough))
    step = next(m * power for m in (1, 2, 5, 10) if m * power >= rough)
    start, end = math.floor(low / step), math.ceil(high / step)
    return [number * step for number in range(start, end + 1)]


def _is_number(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and math.isfinite(value)


def _time(value: object) -> float:
    parsed = datetime.fromisoformat(str(value))
    return (parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)).timestamp()


def _label(x: float, y: float, text: object, anchor: str = "middle", color: str = "#5b6573") -> str:
    return (
        f'<text x="{x:.1f}" y="{y:.1f}" text-anchor="{anchor}" fill="{color}">'
        f"{svg_text(text)}</text>"
    )


def _line(x1: float, y1: float, x2: float, y2: float) -> str:
    return f'<line x1="{x1:.1f}" y1="{y1:.1f}" x2="{x2:.1f}" y2="{y2:.1f}" stroke="#d9dee5"/>'


def _document(height: float, label: str, parts: list[str]) -> str:
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {height:.0f}" '
        f'width="{WIDTH}" height="{height:.0f}" role="img" aria-label="{svg_text(label)}" '
        f'font-family="sans-serif" font-size="12">{"".join(parts)}</svg>'
    )


def _bars(option: dict[str, Any], label: str) -> str:
    names = option["yAxis"]["data"]
    values = [value if _is_number(value) else 0 for value in option["series"][0]["data"]]
    left, right, top = 180.0, 60.0, 8.0
    ticks = _ticks(min(0, *values), max(0, *values))
    scale = (WIDTH - left - right) / (ticks[-1] - ticks[0])
    bottom = top + BAR_HEIGHT * len(values)
    zero = left + (0 - ticks[0]) * scale
    parts = []
    for tick in ticks:
        x = left + (tick - ticks[0]) * scale
        parts += [_line(x, top, x, bottom), _label(x, bottom + 16, _number(tick))]
    for index, (name, value) in enumerate(zip(names, values, strict=True)):
        y = top + index * BAR_HEIGHT
        width = abs(value) * scale
        x = zero if value >= 0 else zero - width
        bar = f'x="{x:.1f}" y="{y + 4:.1f}" width="{width:.1f}" height="{BAR_HEIGHT - 8}"'
        parts += [
            f'<rect {bar} rx="2" fill="{COLORS[0]}"/>',
            _label(left - 8, y + BAR_HEIGHT / 2 + 4, _short(name), "end", "#1d2733"),
        ]
        if value >= 0:
            parts.append(_label(x + width + 4, y + BAR_HEIGHT / 2 + 4, _number(value), "start"))
    parts.append(_label((left + WIDTH - right) / 2, bottom + 36, option["xAxis"].get("name", "")))
    return _document(bottom + 46, label, parts)


def _points(option: dict[str, Any], label: str) -> str:
    axis = option["xAxis"]
    kind = axis["type"]
    series: list[tuple[dict[str, Any], list[tuple[float, float] | None]]] = []
    for item in option["series"]:
        points: list[tuple[float, float] | None] = []
        for index, entry in enumerate(item["data"]):
            raw_x, y = entry if isinstance(entry, list) else (index, entry)
            x = _time(raw_x) if kind == "time" else float(raw_x)
            points.append((x, float(y)) if _is_number(y) else None)
        series.append((item, points))
    known = [point for _, points in series for point in points if point]
    left, right, top, bottom = 70.0, 20.0, 34.0 if len(series) > 1 else 12.0, HEIGHT - 50.0
    y_ticks = _ticks(min(y for _, y in known), max(y for _, y in known))
    x_low, x_high = min(x for x, _ in known), max(x for x, _ in known)
    x_ticks: list[tuple[float, str]]
    if kind == "value":
        numbers = _ticks(x_low, x_high)
        x_low, x_high = numbers[0], numbers[-1]
        x_ticks = [(tick, _number(tick)) for tick in numbers]
    elif kind == "time":
        steps = [x_low + (x_high - x_low) * step / 5 for step in range(6)]
        shape = "%Y-%m-%d" if x_high - x_low > 5 * 86400 else "%m-%d %H:%M"
        x_ticks = [(tick, datetime.fromtimestamp(tick, UTC).strftime(shape)) for tick in steps]
    else:
        every = max(1, math.ceil(len(axis["data"]) / 8))
        x_ticks = [
            (float(index), _short(name)[:12])
            for index, name in enumerate(axis["data"])
            if index % every == 0
        ]
    x_scale = (WIDTH - left - right) / ((x_high - x_low) or 1)
    y_scale = (bottom - top) / (y_ticks[-1] - y_ticks[0])

    def place(point: tuple[float, float]) -> tuple[float, float]:
        return left + (point[0] - x_low) * x_scale, bottom - (point[1] - y_ticks[0]) * y_scale

    parts = []
    for tick in y_ticks:
        y = place((x_low, tick))[1]
        parts += [_line(left, y, WIDTH - right, y), _label(left - 6, y + 4, _number(tick), "end")]
    for tick, text in x_ticks:
        parts.append(_label(place((tick, y_ticks[0]))[0], bottom + 18, text))
    for number, (item, points) in enumerate(series):
        color = COLORS[number % len(COLORS)]
        if item["type"] == "scatter":
            for point in points:
                if point:
                    x, y = place(point)
                    parts.append(
                        f'<circle cx="{x:.1f}" cy="{y:.1f}" r="3" fill="{color}" opacity="0.7"/>'
                    )
        else:
            path, pen = [], "M"
            for point in points:
                if point is None:
                    pen = "M"
                    continue
                x, y = place(point)
                path.append(f"{pen}{x:.1f} {y:.1f}")
                pen = "L"
            parts.append(
                f'<path d="{" ".join(path)}" fill="none" stroke="{color}" stroke-width="2"/>'
            )
        if len(series) > 1:
            x = left + number * 150
            parts += [
                f'<rect x="{x:.1f}" y="8" width="10" height="10" fill="{color}"/>',
                _label(x + 15, 17, _short(item.get("name", "")), "start"),
            ]
    parts.append(_label((left + WIDTH - right) / 2, HEIGHT - 10, axis.get("name", "")))
    return _document(HEIGHT, label, parts)


def chart_svg(option: dict[str, Any] | None, label: str = "Chart") -> str | None:
    if not option:
        return None
    try:
        kinds = {item["type"] for item in option["series"]}
        if (
            kinds == {"bar"}
            and option["yAxis"]["type"] == "category"
            and len(option["series"]) == 1
        ):
            return _bars(option, label)
        if kinds <= {"line", "scatter"} and option["xAxis"]["type"] in {
            "value",
            "time",
            "category",
        }:
            return _points(option, label)
    except (KeyError, TypeError, ValueError, IndexError, AttributeError, OverflowError):
        return None  # Not one of our own options.
    return None
