"""Choose a chart from the shape of a query result and build its ECharts option.

The rules are deterministic. A result that fits none of them is shown as a table only.
The options are plain JSON, so they can be sent to the browser and saved with a message.
"""

from typing import Any, Literal

from pydantic import BaseModel

from app.data.query_runner import QueryResult

MAX_BARS = 30
BAR_COLOR = "#3d7ab5"
LINE_COLOR = "#2a9d8f"

ColumnKind = Literal["number", "time", "category", "other"]

_NUMBER_TYPES = frozenset(
    {
        "TINYINT",
        "SMALLINT",
        "INTEGER",
        "BIGINT",
        "HUGEINT",
        "UTINYINT",
        "USMALLINT",
        "UINTEGER",
        "UBIGINT",
        "UHUGEINT",
        "FLOAT",
        "DOUBLE",
        "DECIMAL",
    }
)
# Whole numbers with these names are positions in time, not quantities.
_PERIOD_NAMES = frozenset({"year", "quarter", "month", "week", "day", "hour"})


class KPI(BaseModel):
    label: str
    value: int | float


class Visualization(BaseModel):
    kind: Literal["bar", "line", "scatter", "kpi", "table"]
    option: dict[str, Any] | None = None  # Set for bar, line and scatter.
    kpi: KPI | None = None
    note: str | None = None


def column_kind(name: str, dtype: str) -> ColumnKind:
    base = dtype.upper().split("(")[0].strip()
    if dtype.endswith("]"):  # Lists, such as INTEGER[].
        return "other"
    if base in _NUMBER_TYPES:
        is_period = name.lower() in _PERIOD_NAMES and "INT" in base
        return "time" if is_period else "number"
    if base == "DATE" or base.startswith("TIMESTAMP"):
        return "time"
    if base in {"VARCHAR", "BOOLEAN", "ENUM"}:
        return "category"
    return "other"


def _label(value: object) -> str:
    if value is None:
        return "(missing)"
    return str(value).lower() if isinstance(value, bool) else str(value)


def _value_axis(name: str) -> dict[str, Any]:
    return {
        "type": "value",
        "name": name,
        "nameLocation": "middle",
        "nameGap": 32,
        "splitLine": {"lineStyle": {"color": "rgba(128,140,160,0.22)"}},
    }


def _base_option(trigger: str) -> dict[str, Any]:
    return {
        "grid": {"left": 24, "right": 24, "top": 24, "bottom": 32, "containLabel": True},
        "tooltip": {"trigger": trigger},
    }


def _bar(labels: list[str], values: list[Any], name: str) -> Visualization:
    note = None
    if len(labels) > MAX_BARS:
        note = f"The chart shows the first {MAX_BARS} of {len(labels)} rows."
    option = _base_option("axis")
    option.update(
        {
            "xAxis": _value_axis(name),
            "yAxis": {
                "type": "category",
                "data": labels[:MAX_BARS],
                "inverse": True,  # Keeps the order of the query, top to bottom.
                "axisLabel": {"width": 140, "overflow": "truncate"},
            },
            "series": [
                {
                    "type": "bar",
                    "name": name,
                    "data": values[:MAX_BARS],
                    "barMaxWidth": 22,
                    "itemStyle": {"color": BAR_COLOR},
                }
            ],
        }
    )
    return Visualization(kind="bar", option=option, note=note)


def _line(x: list[Any], y: list[Any], x_name: str, y_name: str, is_date: bool) -> Visualization:
    points = sorted(
        ((a, b) for a, b in zip(x, y, strict=True) if a is not None), key=lambda p: p[0]
    )
    if len(points) < 2:
        return Visualization(kind="table")
    series: dict[str, Any] = {
        "type": "line",
        "name": y_name,
        "itemStyle": {"color": LINE_COLOR},
        "lineStyle": {"color": LINE_COLOR},
    }
    if is_date:  # A time axis spaces uneven dates correctly.
        x_axis: dict[str, Any] = {"type": "time"}
        series["data"] = [[a, b] for a, b in points]
    else:
        x_axis = {"type": "category", "data": [str(a) for a, _ in points], "name": x_name}
        series["data"] = [b for _, b in points]
    option = _base_option("axis") | {
        "xAxis": x_axis,
        "yAxis": _value_axis(y_name),
        "series": [series],
    }
    return Visualization(kind="line", option=option)


def _scatter(x: list[Any], y: list[Any], x_name: str, y_name: str) -> Visualization:
    points = [[a, b] for a, b in zip(x, y, strict=True) if a is not None and b is not None]
    if len(points) < 2:
        return Visualization(kind="table")
    option = _base_option("item") | {
        "xAxis": _value_axis(x_name) | {"scale": True},
        "yAxis": _value_axis(y_name) | {"scale": True},
        "series": [{"type": "scatter", "data": points, "itemStyle": {"color": BAR_COLOR}}],
    }
    return Visualization(kind="scatter", option=option)


def visualize(result: QueryResult) -> Visualization:
    table = Visualization(kind="table")
    kinds = [column_kind(c.name, c.dtype) for c in result.columns]
    names = [c.name for c in result.columns]
    if not result.rows:
        return table
    values = [list(column) for column in zip(*result.rows, strict=True)]

    if kinds == ["number"] or (kinds == ["time"] and names[0].lower() in _PERIOD_NAMES):
        value = values[0][0]
        if len(result.rows) == 1 and isinstance(value, int | float):
            return Visualization(kind="kpi", kpi=KPI(label=names[0], value=value))
        return table
    if len(kinds) != 2 or len(result.rows) < 2:
        return table
    if kinds == ["number", "number"]:
        return _scatter(values[0], values[1], names[0], names[1])
    if "number" not in kinds:
        return table

    y = kinds.index("number")
    x = 1 - y
    # Repeated x values mean the rows hold more than one series.
    if len(set(values[x])) != len(values[x]):
        return table
    if kinds[x] == "time":
        is_date = result.columns[x].dtype.upper().startswith(("DATE", "TIMESTAMP"))
        return _line(values[x], values[y], names[x], names[y], is_date)
    if kinds[x] == "category":
        return _bar([_label(v) for v in values[x]], values[y], names[y])
    return table
