import asyncio
from typing import cast

import pytest

from app.data.query_runner import QueryResult, ResultColumn
from app.llm.client import LLMClient
from app.llm.explanation import (
    MAX_PROMPT_ROWS,
    Explanation,
    build_messages,
    explain_result,
    unsupported_numbers,
)
from app.llm.types import CompletionRequest, CompletionResponse, LLMConfig

RESULT = QueryResult(
    columns=[ResultColumn(name=n, dtype="VARCHAR") for n in ("month", "sales", "share")],
    rows=[["2026-03-01", 1234567.891, 0.254], ["2026-04-01", -42, 0.1]],
)
QUESTION = "Top 5 months in 2025?"


class StubClient:
    def __init__(self, *replies: str) -> None:
        self.replies = list(replies)
        self.requests: list[CompletionRequest] = []

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        self.requests.append(request)
        return CompletionResponse(content=self.replies.pop(0), model="m", finish_reason="stop")


def explain(stub: StubClient, result: QueryResult = RESULT) -> Explanation:
    return asyncio.run(
        explain_result(
            cast(LLMClient, stub),
            LLMConfig(model="m"),
            question=QUESTION,
            sql="SELECT 1",
            result=result,
        )
    )


@pytest.mark.parametrize(
    "answer",
    [
        "Sales were 1,234,567.89 in March 2026.",
        "Sales were about 1.23 million, or 1,234,568.",
        "Sales were 12,34,568.",
        "The share was 25.4%, then 10 percent.",
        "Sales fell by 42 on April 1st, within the top 5 of 2025.",
        "Q3 is not covered; 2 rows came back.",
    ],
)
def test_accepts_numbers_that_have_a_source(answer: str) -> None:
    assert unsupported_numbers(answer, RESULT, QUESTION, "SELECT 1") == []


@pytest.mark.parametrize(
    "answer",
    [
        "Sales were 1,300,000.",
        "The total was 1,234,525.",
        "Growth was 87%.",
        "Sales were 9.9 million.",
        "That is 43 fewer.",
    ],
)
def test_finds_numbers_without_a_source(answer: str) -> None:
    assert unsupported_numbers(answer, RESULT, QUESTION, "SELECT 1")


def test_returns_a_grounded_answer() -> None:
    answer = explain(StubClient("<think>7777</think>March had 1,234,567.89."))

    assert answer.text == "March had 1,234,567.89."
    assert answer.from_model and len(answer.responses) == 1


def test_retries_and_names_the_bad_number() -> None:
    stub = StubClient("The total was 999.", "April changed by -42.")

    answer = explain(stub)

    assert answer.from_model and len(answer.responses) == 2
    assert "999" in stub.requests[1].messages[-1].content


def test_falls_back_when_the_model_keeps_inventing() -> None:
    answer = explain(StubClient("It was 999.", "It was 888."))

    assert not answer.from_model
    assert "999" not in answer.text and "888" not in answer.text
    assert "2 rows" in answer.text


def test_does_not_call_the_model_for_an_empty_result() -> None:
    stub = StubClient()

    answer = explain(stub, RESULT.model_copy(update={"rows": []}))

    assert not answer.from_model and not stub.requests


def test_sends_a_limited_number_of_rows() -> None:
    big = RESULT.model_copy(update={"rows": [["x" * 500, i, 0] for i in range(200)]})

    content = build_messages(big, QUESTION, "SELECT 1")[1].content

    assert f"{MAX_PROMPT_ROWS} of 200 rows" in content
    assert "x" * 101 not in content
