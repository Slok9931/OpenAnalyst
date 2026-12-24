"""One HTML file with the charts, tables and queries of a dashboard or a conversation.

The file needs no network and runs no script, so it can be mailed and opened anywhere. Its
print styles make it the source of the PDF too, which the browser writes.
"""

import re
from collections.abc import Iterable, Sequence
from datetime import UTC, datetime
from itertools import groupby
from typing import Any

from pydantic import BaseModel

from app.exports.charts import chart_svg, svg_text
from app.exports.notebook import html_table
from app.exports.steps import Step
from app.models import DashboardItem

MAX_ROWS = 100
_BOLD = re.compile(r"\*\*(?=\S)(.+?)(?<=\S)\*\*")
_CSP = "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"
_STYLE = """
@page { margin: 16mm }
* { box-sizing: border-box }
body { font: 15px/1.5 system-ui, sans-serif; color: #1d2733; max-width: 860px;
  margin: 0 auto; padding: 32px 20px }
h1 { font-size: 26px; margin: 0 }
h2 { font-size: 18px; margin: 0 0 8px; break-after: avoid }
section { border-top: 1px solid #d9dee5; margin-top: 28px; padding-top: 20px }
p, li, h1, h2 { overflow-wrap: anywhere }
.text { white-space: pre-line }
ul { margin: 8px 0; padding-left: 20px }
.muted { color: #5b6573; font-size: 13px }
.kpi { font-size: 34px; font-weight: 600; margin: 0 }
svg { display: block; width: 100%; height: auto; break-inside: avoid; margin: 12px 0 }
.scroll { overflow-x: auto }
table { border-collapse: collapse; font-size: 13px; margin: 12px 0 }
th, td { border: 1px solid #d9dee5; padding: 4px 8px; text-align: left; vertical-align: top }
th { background: #f3f5f8 }
tr { break-inside: avoid }
pre { background: #f3f5f8; border-radius: 6px; font-size: 12px; padding: 10px;
  white-space: pre-wrap; overflow-wrap: anywhere }
@media print { body { max-width: none; padding: 0; font-size: 11pt } .scroll { overflow: visible } }
""".strip()


class Table(BaseModel):
    columns: list[str]
    rows: list[list[Any]]


class Section(BaseModel):
    title: str
    texts: list[str] = []
    notes: list[str] = []
    kpi: str | None = None
    charts: list[dict[str, Any]] = []
    tables: list[Table] = []
    code: str | None = None


def _kpi(chart: dict[str, Any] | None) -> str | None:
    kpi = (chart or {}).get("kpi")
    if not kpi:
        return None
    value = kpi["value"]
    return f"{value:,}" if isinstance(value, int) else f"{value:,.6g}"


def dashboard_sections(items: Iterable[DashboardItem]) -> list[Section]:
    sections = []
    for item in items:
        option = item.chart.get("option")
        result = item.result
        notes = [item.chart["note"]] if item.chart.get("note") else []
        notes.append(f"Data as of {item.refreshed_at:%Y-%m-%d %H:%M} UTC")
        table = Table(
            columns=[column["name"] for column in result["columns"]],
            rows=result["rows"],
        )
        sections.append(
            Section(
                title=item.title,
                texts=[item.note] if item.note else [],
                notes=notes,
                kpi=_kpi(item.chart),
                charts=[option] if option else [],
                tables=[] if item.chart.get("kpi") else [table],
                code=item.sql,
            )
        )
    return sections


def conversation_sections(steps: Iterable[Step]) -> list[Section]:
    sections = []
    for step in steps:
        chart, python = step.chart or {}, step.python or {}
        tables = []
        if step.columns and not chart.get("kpi"):
            tables.append(Table(columns=step.columns, rows=step.rows))
        for table in python.get("tables", []):
            tables.append(Table(columns=table["columns"], rows=table["rows"]))
        sections.append(
            Section(
                title=step.question,
                texts=[text for text in (step.answer, *python.get("texts", [])) if text],
                notes=[note for note in (chart.get("note"), *step.assumptions) if note],
                kpi=_kpi(chart),
                charts=[c for c in (chart.get("option"), *python.get("charts", [])) if c],
                tables=tables,
                code=step.code or step.sql,
            )
        )
    return sections


def _table(table: Table) -> str:
    rows = table.rows[:MAX_ROWS]
    html = f'<div class="scroll">{html_table(table.columns, rows)}</div>'
    if len(table.rows) > MAX_ROWS:
        html += f'<p class="muted">First {MAX_ROWS} rows</p>'
    return html


def _answer_html(text: str) -> str:
    """Bold text and lists, the only Markdown an answer may hold."""
    parts: list[str] = []
    for is_list, lines in groupby(text.splitlines(), key=lambda line: line.startswith("- ")):
        shown = [
            _BOLD.sub(
                r"<strong>\1</strong>", str(svg_text(line.removeprefix("- ") if is_list else line))
            )
            for line in lines
        ]
        if is_list:
            parts.append(f'<ul dir="auto">{"".join(f"<li>{line}</li>" for line in shown)}</ul>')
        elif body := "\n".join(shown).strip():
            parts.append(f'<p class="text" dir="auto">{body}</p>')
    return "".join(parts)


def _section(section: Section) -> str:
    parts = [f'<h2 dir="auto">{svg_text(section.title)}</h2>']
    if section.kpi:
        parts.append(f'<p class="kpi">{svg_text(section.kpi)}</p>')
    parts += [_answer_html(text) for text in section.texts]
    for option in section.charts:
        missing = '<p class="muted">This chart can only be seen in the app.</p>'
        parts.append(chart_svg(option, section.title) or missing)
    parts += [_table(table) for table in section.tables]
    parts += [f'<p class="muted" dir="auto">{svg_text(note)}</p>' for note in section.notes]
    if section.code:
        parts.append(f"<pre>{svg_text(section.code)}</pre>")
    return f"<section>{''.join(parts)}</section>"


def to_html(title: str, sections: Sequence[Section]) -> str:
    name = svg_text(title)
    made = f"{datetime.now(UTC):%Y-%m-%d}"
    body = "\n".join(_section(section) for section in sections)
    return (
        '<!DOCTYPE html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'
        f'<meta http-equiv="Content-Security-Policy" content="{_CSP}">\n'
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
        f"<title>{name}</title>\n<style>{_STYLE}</style>\n</head>\n<body>\n"
        f'<h1 dir="auto">{name}</h1>\n'
        f'<p class="muted">Made with OpenAnalyst on {made}</p>\n{body}\n</body>\n</html>\n'
    )
