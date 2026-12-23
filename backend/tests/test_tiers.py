import asyncio
from typing import cast

import pytest

from app.data.query_runner import QueryResult, ResultColumn
from app.data.sql_validator import DestructiveSQLError
from app.llm.client import LLMClient
from app.llm.errors import LLMTimeoutError
from app.llm.repair import Attempt, Outcome
from app.llm.replies import SQLGenerationError
from app.llm.strategy import Strategy
from app.llm.tiers import Tier, answer_in_tiers
from app.llm.types import CompletionRequest, CompletionResponse, LLMConfig
from tests.test_query_spec import ScriptedClient

ROWS = {"SELECT 1": [[1]], "SELECT 2": [[2]], "SELECT 0": []}


class Down(ScriptedClient):
    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        raise LLMTimeoutError("slow")


def answer(*clients: ScriptedClient, samples: int = 1) -> Outcome:
    async def execute(sql: str) -> tuple[str, QueryResult]:
        if sql not in ROWS:
            raise DestructiveSQLError("no")
        return sql, QueryResult(columns=[ResultColumn(name="a", dtype="INT")], rows=ROWS[sql])

    async def run() -> Outcome:
        attempts: list[Attempt] = []
        config, strategy = LLMConfig(model="m"), Strategy(samples=samples)
        steps = answer_in_tiers(
            [Tier(cast(LLMClient, client), config, strategy) for client in clients],
            schema_text="Table: dataset",
            question="What is the running total?",
            history=[],
            execute=execute,
            attempts=attempts,
        )
        outcomes = [step async for step in steps if isinstance(step, Outcome)]
        assert len(outcomes) == 1
        return outcomes[0]

    return asyncio.run(run())


def test_a_confident_first_answer_is_final() -> None:
    large = ScriptedClient("SELECT 2")

    outcome = answer(ScriptedClient("SELECT 1"), large)

    assert (outcome.sql, outcome.tier) == ("SELECT 1", 0)
    assert not large.requests


@pytest.mark.parametrize(
    "small",
    [
        ScriptedClient("no", "no", "no"),
        ScriptedClient("CANNOT_ANSWER: unsure"),
        ScriptedClient("SELECT 0", "SELECT 0"),
        Down(),
    ],
    ids=["unusable", "refused", "empty", "unavailable"],
)
def test_escalates_when_the_first_model_fails(small: ScriptedClient) -> None:
    outcome = answer(small, ScriptedClient("SELECT 2"))

    assert (outcome.sql, outcome.tier) == ("SELECT 2", 1)


def test_escalates_when_the_samples_disagree() -> None:
    small = ScriptedClient("SELECT 1", "SELECT 2", "no")

    outcome = answer(small, ScriptedClient(*["SELECT 2"] * 3), samples=3)

    assert (outcome.sql, outcome.tier, outcome.agreement) == ("SELECT 2", 1, 1.0)


def test_an_unsure_answer_is_kept_if_the_larger_model_fails() -> None:
    outcome = answer(ScriptedClient("SELECT 0", "SELECT 0"), Down())

    assert outcome.sql == "SELECT 0" and outcome.result is not None


def test_the_last_error_is_raised_if_nobody_answers() -> None:
    with pytest.raises(SQLGenerationError):
        answer(Down(), ScriptedClient("no", "no", "no"))


def test_a_destructive_query_is_never_escalated() -> None:
    large = ScriptedClient("SELECT 2")

    with pytest.raises(DestructiveSQLError):
        answer(ScriptedClient("SELECT 9"), large)
    assert not large.requests
