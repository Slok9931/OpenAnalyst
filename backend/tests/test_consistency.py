import asyncio
from typing import cast

import pytest

from app.data.query_runner import QueryExecutionError, QueryResult, ResultColumn
from app.llm.client import LLMClient
from app.llm.errors import LLMTimeoutError
from app.llm.repair import SAMPLE_TEMPERATURE, Attempt, Outcome, result_key, write_and_run
from app.llm.strategy import Strategy
from app.llm.types import CompletionRequest, CompletionResponse, LLMConfig
from tests.test_query_spec import ScriptedClient

HARD = "What is the running total by day?"
ROWS = {"SELECT 1": [[1]], "SELECT 1.0": [[1]], "SELECT 2": [[2]], "SELECT 3": []}


def result(rows: list) -> QueryResult:
    return QueryResult(columns=[ResultColumn(name="a", dtype="BIGINT")], rows=rows)


def answer(
    client: ScriptedClient, question: str = HARD, samples: int = 3
) -> tuple[Outcome, list[Attempt]]:
    async def execute(sql: str) -> tuple[str, QueryResult]:
        if sql not in ROWS:
            raise QueryExecutionError("broken")
        return sql, result(ROWS[sql])

    attempts: list[Attempt] = []

    async def run() -> Outcome:
        steps = write_and_run(
            cast(LLMClient, client),
            LLMConfig(model="m", temperature=0.0),
            schema_text="Table: dataset",
            question=question,
            history=[],
            execute=execute,
            attempts=attempts,
            strategy=Strategy(samples=samples),
        )
        return [step async for step in steps if isinstance(step, Outcome)][-1]

    return asyncio.run(run()), attempts


def test_the_result_most_samples_agree_on_wins() -> None:
    client = ScriptedClient("SELECT 2", "SELECT 1", "SELECT 1.0")

    outcome, attempts = answer(client)

    assert outcome.sql == "SELECT 1" and outcome.agreement == pytest.approx(2 / 3)
    assert len(attempts) == 3 and all(attempt.sample for attempt in attempts)
    temperatures = [request.config.temperature for request in client.requests]
    assert temperatures == [0.0, SAMPLE_TEMPERATURE, SAMPLE_TEMPERATURE]


def test_failed_empty_and_refused_samples_do_not_vote() -> None:
    client = ScriptedClient("SELECT broken", "SELECT 3", "CANNOT_ANSWER: no", "SELECT 2")

    outcome, _ = answer(client, samples=4)

    assert outcome.sql == "SELECT 2" and outcome.agreement == 0.25


def test_repairs_as_usual_if_every_sample_fails() -> None:
    client = ScriptedClient("no", "no", "SELECT broken", "SELECT 1")

    outcome, attempts = answer(client)

    assert outcome.sql == "SELECT 1" and outcome.agreement is None
    assert [attempt.sample for attempt in attempts] == [True, True, True, False]


def test_easy_questions_are_not_sampled() -> None:
    client = ScriptedClient("SELECT 1")

    assert answer(client, "How many orders?")[0].agreement is None
    assert len(client.requests) == 1


def test_a_provider_failure_is_not_hidden() -> None:
    class Down(ScriptedClient):
        async def complete(self, request: CompletionRequest) -> CompletionResponse:
            raise LLMTimeoutError("slow")

    with pytest.raises(LLMTimeoutError):
        answer(Down())


def test_results_are_compared_by_rows() -> None:
    assert result_key(result([[1], [0.1 + 0.2]])) == result_key(result([[0.3], [1]]))
    assert result_key(result([[1]])) != result_key(result([[2]]))
