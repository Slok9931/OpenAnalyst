import asyncio
from typing import Any, cast

import pytest

from app.llm.client import LLMClient
from app.llm.errors import LLMInvalidRequestError
from app.llm.strategy import DEFAULT_STRATEGY, Strategy
from app.llm.text_to_sql import (
    MAX_QUESTION_CHARS,
    SQLGenerationError,
    build_messages,
    generate_sql,
    parse_reply,
)
from app.llm.types import CompletionRequest, CompletionResponse, LLMConfig


class StubClient:
    def __init__(self, content: str, finish_reason: str = "stop") -> None:
        self.reply = CompletionResponse(content=content, model="m", finish_reason=finish_reason)
        self.requests: list[CompletionRequest] = []

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        self.requests.append(request)
        return self.reply


def run(stub: StubClient, strategy: Strategy = DEFAULT_STRATEGY) -> Any:
    return asyncio.run(
        generate_sql(
            cast(LLMClient, stub),
            LLMConfig(model="m"),
            schema_text="Table: dataset (3 rows, 1 cols)",
            question="How many rows?",
            strategy=strategy,
        )
    )


def test_sends_schema_and_question_and_returns_sql() -> None:
    stub = StubClient('```sql\nSELECT COUNT(*) AS "rows" FROM dataset;\n```')

    result = run(stub)

    assert result.sql == 'SELECT COUNT(*) AS "rows" FROM dataset'
    assert result.refusal is None
    system, user = stub.requests[0].messages
    assert system.role == "system" and "DuckDB" in system.content
    assert "Table: dataset" in user.content and "How many rows?" in user.content


@pytest.mark.parametrize(
    "reply",
    ["SELECT 1", "<think>SELECT 2</think>\n```\nSELECT 1\n```", "Here:\n```SQL\nSELECT 1;\n```"],
)
def test_accepts_common_reply_shapes(reply: str) -> None:
    assert parse_reply(reply) == ("SELECT 1", None)


def test_reports_a_refusal() -> None:
    assert parse_reply("CANNOT_ANSWER: no date column") == (None, "no date column")


@pytest.mark.parametrize("reply", ["", "I am not sure.", "```sql\nDROP TABLE dataset\n```"])
def test_rejects_replies_without_a_select(reply: str) -> None:
    with pytest.raises(SQLGenerationError):
        parse_reply(reply)


def test_rejects_a_cut_off_reply() -> None:
    with pytest.raises(SQLGenerationError):
        run(StubClient("SELECT 1", finish_reason="length"))


@pytest.mark.parametrize("question", ["  ", "x" * (MAX_QUESTION_CHARS + 1)])
def test_rejects_bad_questions(question: str) -> None:
    with pytest.raises(ValueError):
        build_messages("schema", question)


@pytest.mark.parametrize("output", ["json_schema", "tool"])
@pytest.mark.parametrize(
    ("reply", "sql", "refusal"),
    [
        ('{"sql": "SELECT 1;", "refusal": null}', "SELECT 1", None),
        ('{"sql": null, "refusal": "no date column"}', None, "no date column"),
        ("```sql\nSELECT 1\n```", "SELECT 1", None),
    ],
)
def test_constrained_output_is_parsed(
    output: str, reply: str, sql: str | None, refusal: str | None
) -> None:
    stub = StubClient(reply)

    result = run(stub, Strategy(output=output))

    assert (result.sql, result.refusal) == (sql, refusal)
    request = stub.requests[0]
    assert request.reply_schema is not None and request.reply_via == output
    assert "code block" not in request.messages[0].content


def test_falls_back_to_text_if_the_provider_rejects_constrained_output() -> None:
    class Picky(StubClient):
        async def complete(self, request: CompletionRequest) -> CompletionResponse:
            if request.reply_schema is not None:
                raise LLMInvalidRequestError("response_format is not supported")
            return await super().complete(request)

    stub = Picky("```sql\nSELECT 1\n```")

    assert run(stub, Strategy(output="json_schema")).sql == "SELECT 1"
    assert "code block" in stub.requests[0].messages[0].content


def test_column_names_are_repeated_only_when_asked_for() -> None:
    columns = ["Region", "day"]

    plain = build_messages("schema", "Total?", columns=columns)[-1].content
    strict = build_messages(
        "schema", "Total?", strategy=Strategy(list_columns=True), columns=columns
    )[-1].content

    assert "Use only these columns" not in plain
    assert 'Use only these columns: "Region", "day"' in strict
