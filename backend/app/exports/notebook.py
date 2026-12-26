"""Turn a conversation into a Jupyter notebook or a Python script that runs on its own.

Both read the dataset from a Parquet file next to them, and hold the results as they were when
the question was answered.
"""

import json
from collections.abc import Mapping, Sequence
from typing import Any, Literal

from pydantic import BaseModel

from app.exports.charts import chart_svg, svg_text
from app.exports.steps import Step

MAX_TABLE_ROWS = 50
MAX_COMMENT_ROWS = 10

_SETUP = """# pip install duckdb pandas matplotlib
import duckdb
import matplotlib.pyplot as plt
import pandas as pd

# Download this file from the dataset's page in OpenAnalyst.
DATA_PATH = {path!r}

connection = duckdb.connect()
connection.read_parquet(DATA_PATH).create_view("dataset")

try:
    display
except NameError:  # Not in a notebook.
    display = print"""

_PYTHON_SETUP = """# The analysis code below may also need: pip install numpy scipy statsmodels scikit-learn
import numpy as np

df = pd.read_parquet(DATA_PATH)


def show_text(text):
    print(text)


def show_table(table):
    display(pd.DataFrame(table))


def show_chart(option):
    print("Chart option for https://echarts.apache.org/examples/editor.html")
    print(option)"""


class Cell(BaseModel):
    kind: Literal["markdown", "code"]
    source: str
    outputs: list[dict[str, Any]] = []
    note: str = ""  # The saved result as text, for the script.
    plot: bool = False


def _sql_literal(sql: str) -> str:
    """A readable triple-quoted string where that is safe."""
    if "\\" in sql or '"""' in sql or sql.endswith('"'):
        return repr(sql)
    return f'"""\n{sql}\n"""'


def _text_table(columns: Sequence[str], rows: Sequence[Sequence[Any]]) -> str:
    lines = [" | ".join(columns)]
    lines += [" | ".join("" if v is None else str(v) for v in row) for row in rows]
    return "\n".join(lines)


def _cell_text(value: object) -> str:
    """Ten digits hide float noise such as 0.30000000000000004."""
    if isinstance(value, float):
        value = f"{value:.10g}"
    return "" if value is None else svg_text(value)


def html_table(columns: Sequence[str], rows: Sequence[Sequence[Any]]) -> str:
    head = "".join(f"<th>{svg_text(name)}</th>" for name in columns)
    body = "".join(
        "<tr>" + "".join(f"<td>{_cell_text(v)}</td>" for v in row) + "</tr>" for row in rows
    )
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def _table_output(columns: Sequence[str], rows: Sequence[Sequence[Any]]) -> dict[str, Any]:
    shown = rows[:MAX_TABLE_ROWS]
    return {
        "output_type": "display_data",
        "metadata": {},
        "data": {
            "text/html": html_table(columns, shown),
            "text/plain": _text_table(columns, shown),
        },
    }


def _chart_output(option: dict[str, Any] | None, label: str) -> list[dict[str, Any]]:
    svg = chart_svg(option, label)
    if svg is None:
        return []
    data = {"image/svg+xml": svg, "text/plain": label}
    return [{"output_type": "display_data", "metadata": {}, "data": data}]


def _plot_code(step: Step, name: str) -> str | None:
    """matplotlib code that draws the same chart from the query result."""
    kind = (step.chart or {}).get("kind")
    if kind not in {"bar", "line", "scatter"} or len(set(step.columns)) != 2:
        return None
    x, y = step.columns
    option = (step.chart or {}).get("option") or {}
    # Bars and lines name the measure in their series. A scatter keeps the column order.
    if kind != "scatter" and option.get("series", [{}])[0].get("name") == x:
        x, y = y, x
    if kind == "bar":
        return f"axes = {name}.plot.barh(x={x!r}, y={y!r}, legend=False)\naxes.invert_yaxis()"
    if kind == "line":
        return f"{name}.sort_values({x!r}).plot(x={x!r}, y={y!r})"
    return f"{name}.plot.scatter(x={x!r}, y={y!r})"


def _view(name: str, file: str) -> str:
    return f"connection.read_parquet({file!r}).create_view({name!r})  # Download this one as well."


def build_cells(
    title: str, data_file: str, steps: Sequence[Step], others: Mapping[str, str] | None = None
) -> list[Cell]:
    """`others` holds the file of every further table that the queries read."""
    title = " ".join(title.split())
    setup = _SETUP.format(path=data_file)
    first_view = 'connection.read_parquet(DATA_PATH).create_view("dataset")'
    more = [_view(name, file) for name, file in (others or {}).items()]
    setup = setup.replace(first_view, "\n".join([first_view, *more]))
    cells = [
        Cell(kind="markdown", source=f"# {title}\n\nExported from OpenAnalyst."),
        Cell(kind="code", source=setup),
    ]
    if any(step.code for step in steps):
        cells.append(Cell(kind="code", source=_PYTHON_SETUP))
    for number, step in enumerate(steps, start=1):
        text = f"## {number}. {step.question}"
        if step.answer:
            text += f"\n\n{'Not answered: ' if step.failed else ''}{step.answer}"
        if step.assumptions:
            text += "\n\nAssumptions:\n\n" + "\n".join(f"- {item}" for item in step.assumptions)
        cells.append(Cell(kind="markdown", source=text))
        if step.failed:
            continue
        if step.sql:
            name = f"answer_{number}"
            cells.append(
                Cell(
                    kind="code",
                    source=f"{name} = connection.sql({_sql_literal(step.sql)}).df()\ndisplay({name})",
                    outputs=[_table_output(step.columns, step.rows)] if step.columns else [],
                    note=_text_table(step.columns, step.rows[:MAX_COMMENT_ROWS]),
                )
            )
            if plot := _plot_code(step, name):
                option = (step.chart or {}).get("option")
                outputs = _chart_output(option, step.question)
                cells.append(Cell(kind="code", source=plot, outputs=outputs, plot=True))
        elif step.code:
            saved = step.python or {}
            outputs = [
                {"output_type": "stream", "name": "stdout", "text": f"{text}\n"}
                for text in saved.get("texts", [])
            ]
            outputs += [_table_output(t["columns"], t["rows"]) for t in saved.get("tables", [])]
            for option in saved.get("charts", []):
                outputs += _chart_output(option, step.question)
            cells.append(Cell(kind="code", source=step.code, outputs=outputs))
    return cells


def to_notebook(cells: Sequence[Cell]) -> str:
    items: list[dict[str, Any]] = []
    for number, cell in enumerate(cells):
        item: dict[str, Any] = {
            "id": f"cell-{number}",
            "cell_type": cell.kind,
            "metadata": {},
            "source": cell.source,
        }
        if cell.kind == "code":
            item |= {"execution_count": None, "outputs": cell.outputs}
        items.append(item)
    kernel = {"display_name": "Python 3", "language": "python", "name": "python3"}
    document = {
        "nbformat": 4,
        "nbformat_minor": 5,
        "metadata": {"kernelspec": kernel, "language_info": {"name": "python"}},
        "cells": items,
    }
    return json.dumps(document, ensure_ascii=False, indent=1)


def _comment(text: str) -> str:
    return "\n".join(f"# {line}".rstrip() for line in text.splitlines())


def to_script(cells: Sequence[Cell]) -> str:
    """A script in the "percent" format, which editors can also open as cells."""
    parts = []
    for cell in cells:
        if cell.kind == "markdown":
            parts.append(f"# %% [markdown]\n{_comment(cell.source)}")
            continue
        part = f"# %%\n{cell.source}"
        if cell.plot:
            part += "\nplt.show()"
        if cell.note:
            part += f"\n\n# Result when exported (first {MAX_COMMENT_ROWS} rows):\n"
            part += _comment(cell.note)
        parts.append(part)
    return "\n\n".join(parts) + "\n"
