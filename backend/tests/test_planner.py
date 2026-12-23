import asyncio
from typing import cast

import pytest

from app.data.query_runner import QueryResult, ResultColumn
from app.llm.client import LLMClient
from app.llm.planner import PLAN_PROMPT, is_hard
from app.llm.repair import Attempt, Outcome, write_and_run
from app.llm.strategy import Strategy
from app.llm.types import LLMConfig
from tests.test_query_spec import ScriptedClient

SQL = "```sql\nSELECT 1\n```"
HARD = "For each region, which order has the highest price?"


@pytest.mark.parametrize(
    ("question", "hard"),
    [
        (HARD, True),
        ("What is the running total of sales by day?", True),
        ("Which staff earn more than their manager?", True),
        ("How many orders were placed in the North region?", False),
        ("What is the average price per category?", False),
        ("What are the top 5 products by price?", False),
    ],
)
def test_spots_questions_that_need_several_steps(question: str, hard: bool) -> None:
    assert is_hard(question) is hard


def answer(client: ScriptedClient, question: str, strategy: Strategy) -> Outcome:
    async def execute(sql: str) -> tuple[str, QueryResult]:
        return sql, QueryResult(columns=[ResultColumn(name="a", dtype="BIGINT")], rows=[[1]])

    async def run() -> Outcome:
        attempts: list[Attempt] = []
        steps = write_and_run(
            cast(LLMClient, client),
            LLMConfig(model="m"),
            schema_text="Table: dataset",
            question=question,
            history=[],
            execute=execute,
            attempts=attempts,
            strategy=strategy,
        )
        return [step async for step in steps if isinstance(step, Outcome)][-1]

    return asyncio.run(run())


def test_a_hard_question_is_planned_first() -> None:
    client = ScriptedClient("Steps: rank orders by price in each region", SQL)

    assert answer(client, HARD, Strategy(plan=True)).sql == "SELECT 1"

    planning, writing = client.requests
    assert planning.messages[0].content == PLAN_PROMPT
    assert "rank orders by price" in writing.messages[-1].content


@pytest.mark.parametrize(
    ("question", "strategy"), [(HARD, Strategy()), ("How many orders?", Strategy(plan=True))]
)
def test_other_questions_take_one_call(question: str, strategy: Strategy) -> None:
    client = ScriptedClient(SQL)

    assert answer(client, question, strategy).sql == "SELECT 1"
    assert len(client.requests) == 1


def test_an_empty_plan_is_ignored() -> None:
    client = ScriptedClient("<think>hm</think>", SQL)

    assert answer(client, HARD, Strategy(plan=True)).sql == "SELECT 1"
    assert "plan" not in client.requests[1].messages[-1].content
