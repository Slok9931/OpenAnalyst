from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.llm.examples import Example, format_own_examples, similar_examples
from app.llm.strategy import Strategy
from app.llm.text_to_sql import build_messages
from tests.test_ask_endpoint import SQL, FakeClient, ask, fake, sign_up, upload

__all__ = ["fake"]

REPLY = f"```sql\n{SQL}\n```"
BETTER = 'SELECT "region", AVG("amount") AS typical FROM dataset GROUP BY "region"'


def answered(client: TestClient, fake: FakeClient, headers: dict[str, str]) -> tuple[str, str]:
    """Ask one question. Returns the dataset id and the feedback URL of its answer."""
    dataset_id = upload(client, headers)
    fake.replies = [REPLY, "South has 30."]
    events = ask(client, headers, dataset_id)
    message_id = events[-1][1]["message_id"]
    url = f"/api/v1/conversations/{events[0][1]['id']}/messages/{message_id}/feedback"
    return dataset_id, url


def next_prompt(client: TestClient, fake: FakeClient, headers: dict[str, str], dataset: str) -> str:
    fake.requests.clear()
    fake.replies = [REPLY, "South has 30."]
    ask(client, headers, dataset)
    return fake.requests[0].messages[0].content


def test_an_example_is_used_only_with_consent_and_only_for_its_owner(
    client: TestClient, fake: FakeClient
) -> None:
    owner = sign_up(client, "a@example.com")
    dataset_id, url = answered(client, fake, owner)
    plain = {"rating": "down", "correction": BETTER}

    assert client.put(url, headers=owner, json=plain).status_code == 200
    assert "typical" not in next_prompt(client, fake, owner, dataset_id)

    saved = client.put(url, headers=owner, json={**plain, "use_as_example": True})
    assert saved.json()["use_as_example"] is True and "typical" in saved.json()["correction"]
    prompt = next_prompt(client, fake, owner, dataset_id)
    assert "typical" in prompt and "region VARCHAR, amount BIGINT" in prompt

    other = sign_up(client, "b@example.com")
    assert "typical" not in next_prompt(client, fake, other, upload(client, other))
    assert client.put(url, headers=other, json=plain).status_code == 404
    assert client.delete(url, headers=other).status_code == 404

    assert client.delete(url, headers=owner).status_code == 204
    assert "typical" not in next_prompt(client, fake, owner, dataset_id)


def test_feedback_is_shown_with_the_conversation_and_deleted_with_it(
    client: TestClient, fake: FakeClient
) -> None:
    headers = sign_up(client, "a@example.com")
    dataset_id, url = answered(client, fake, headers)
    client.put(url, headers=headers, json={"rating": "up", "use_as_example": True})
    conversation = url.split("/messages/")[0]

    messages = client.get(conversation, headers=headers).json()["messages"]

    assert messages[0]["feedback"] is None
    assert messages[1]["feedback"] == {"rating": "up", "correction": None, "use_as_example": True}
    assert "user confirmed" in next_prompt(client, fake, headers, dataset_id)
    client.delete(conversation, headers=headers)
    assert "user confirmed" not in next_prompt(client, fake, headers, dataset_id)


@pytest.mark.parametrize(
    "body",
    [
        {"rating": "down", "use_as_example": True},
        {"rating": "down", "correction": "SELECT nope FROM dataset"},
        {"rating": "down", "correction": "DROP TABLE dataset"},
        {"rating": "sideways"},
    ],
)
def test_refuses_feedback_that_would_teach_nothing_or_something_broken(
    client: TestClient, fake: FakeClient, body: dict[str, Any]
) -> None:
    headers = sign_up(client, "a@example.com")
    _, url = answered(client, fake, headers)

    assert client.put(url, headers=headers, json=body).status_code == 422


def test_only_similar_examples_reach_the_prompt() -> None:
    near = Example(columns={"a": "BIGINT"}, question="Average churn by plan?", sql="SELECT 1")
    far = Example(columns={"b": "BIGINT"}, question="Tallest mountain", sql="SELECT 2")

    assert similar_examples("churn per plan", 2, [far, near]) == [near]
    assert format_own_examples("weather today", [near, far]) == ""


def test_prompts_do_not_change_for_users_without_examples() -> None:
    plain = build_messages("schema", "Total by region?", strategy=Strategy(examples=3))
    own = (Example(columns={}, question="unrelated words", sql="SELECT 1"),)
    other = Strategy(examples=3, own_examples=own)

    assert build_messages("schema", "Total by region?", strategy=other) == plain
