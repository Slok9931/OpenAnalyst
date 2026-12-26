import tempfile
from functools import cache
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.llm.vague import find_vague
from benchmarks.runner import prepare_datasets
from benchmarks.suite import SUITES, Question, load_suite
from tests.test_ask_endpoint import SQL, FakeClient, ask, fake, sign_up, upload

__all__ = ["fake"]

QUESTIONS = [q for path in SUITES.values() for q in load_suite(path).questions]


@cache
def _profiles() -> dict[str, Any]:
    with tempfile.TemporaryDirectory() as folder:
        found = prepare_datasets([q.dataset for q in QUESTIONS], Path(folder))
        return {name: dataset.profile for name, dataset in found.items()}


@pytest.mark.parametrize("question", QUESTIONS, ids=lambda question: question.id)
def test_asks_about_vague_questions_and_only_those(question: Question) -> None:
    found = find_vague(question.question, _profiles()[question.dataset])

    assert (found is not None) is question.expects_clarification, found


@pytest.mark.parametrize(
    "question",
    [
        "Which region is the best by quantity?",
        "Top 5 regions by revenue",
        "Which region has the most orders?",
        "What is the average unit price in our best region, North?",
        "Which orders had a discount over 0.1?",
        "Should we worry about orders with a quantity below 2? List them.",
        "Orders per month",
        "Compare North and South",
    ],
)
def test_leaves_clear_questions_alone(question: str) -> None:
    assert find_vague(question, _profiles()["orders"]) is None


def test_offers_answers_made_from_the_table() -> None:
    best = find_vague("Which region is best?", _profiles()["orders"])
    worst = find_vague("Which region is the worst?", _profiles()["orders"])
    fair = find_vague("Is the salary fair?", _profiles()["employees"])

    assert best and worst and fair
    assert best.options == ["Highest total quantity", "Highest average unit_price", "Most rows"]
    assert worst.options[0] == "Lowest total quantity" and worst.options[-1] == "Fewest rows"
    assert fair.options[0] == "Compare average salary"


def test_the_users_own_metrics_come_first_and_settle_a_question() -> None:
    metrics = {"net revenue": "SUM(quantity * unit_price)"}
    found = find_vague("Which region is best?", _profiles()["orders"], metrics)

    assert found and found.options[0] == "Highest net revenue"
    assert find_vague("Best region by net revenue", _profiles()["orders"], metrics) is None


def test_a_judging_word_that_is_data_is_not_a_judgement() -> None:
    column = {"name": "rating", "dtype": "VARCHAR", "semantic_type": "category"}
    profile = {"columns": [column | {"top_values": [{"value": "Good"}, {"value": "Bad"}]}]}

    assert find_vague("List the good reviews", profile) is None
    assert find_vague("Which review is best?", profile) is not None


def test_a_vague_question_is_answered_with_choices_and_no_model(
    client: TestClient, fake: FakeClient
) -> None:
    headers = sign_up(client, "a@example.com")
    dataset_id = upload(client, headers)
    fake.route = "SQL"

    first = ask(client, headers, dataset_id, question="Which region is best?")
    conversation_id = first[0][1]["id"]
    answer = dict(first)["answer"]
    assert "best" in answer["text"] and answer["from_model"] is False
    assert answer["follow_ups"][-1] == "Most rows" and dict(first)["done"]["total_tokens"] == 0
    saved = client.get(f"/api/v1/conversations/{conversation_id}", headers=headers).json()
    assert saved["messages"][-1]["result_metadata"]["follow_ups"] == answer["follow_ups"]

    # The choice and the question reach the model together, and it is not asked about again.
    fake.replies = [f"```sql\n{SQL}\n```", "South has 30."]
    second = ask(client, headers, dataset_id, conversation_id, question=answer["follow_ups"][0])
    assert second[-1][0] == "done"
    prompt = fake.requests[0].messages[-1].content
    assert "Which region is best?" in prompt and answer["follow_ups"][0] in prompt
