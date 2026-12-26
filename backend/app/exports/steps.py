"""The answered questions of a conversation, in the shape the exporters need."""

from collections.abc import Iterable
from typing import Any

from pydantic import BaseModel

from app.models import Message


class Step(BaseModel):
    question: str
    answer: str = ""
    failed: bool = False
    sql: str | None = None
    tables: dict[str, str] = {}  # The other datasets of the query, by name.
    columns: list[str] = []
    rows: list[list[Any]] = []
    row_count: int = 0
    chart: dict[str, Any] | None = None  # A saved Visualization.
    assumptions: list[str] = []
    code: str | None = None
    python: dict[str, Any] | None = None  # A saved SandboxOutput.


def steps_from_messages(messages: Iterable[Message]) -> list[Step]:
    steps: list[Step] = []
    for message in messages:
        if message.role == "user":
            steps.append(Step(question=message.content))
            continue
        if not steps:
            continue
        metadata = message.result_metadata or {}
        result = metadata.get("result") or {}
        rows = result.get("rows", [])
        steps[-1] = Step(
            question=steps[-1].question,
            answer=message.content,
            failed=bool(metadata.get("error")),
            sql=message.sql_query,
            tables=metadata.get("tables") or {},
            columns=[column["name"] for column in result.get("columns", [])],
            rows=rows,
            row_count=metadata.get("row_count", len(rows)),
            chart=metadata.get("chart"),
            assumptions=[item["text"] for item in metadata.get("assumptions") or []],
            code=metadata.get("code"),
            python=metadata.get("python"),
        )
    return steps
