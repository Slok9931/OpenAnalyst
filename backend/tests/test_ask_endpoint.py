import json
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.llm import CompletionRequest, CompletionResponse, LLMAuthenticationError, Usage
from app.llm.factory import get_llm_client
from app.main import app

CSV = b"region,amount\nnorth,10\nsouth,30\nnorth,5\n"
SQL = 'SELECT "region", SUM("amount") AS total FROM dataset GROUP BY "region" ORDER BY total DESC'
PROVIDER = {"provider": "groq", "model": "test-model", "api_key": "gsk_askTestKey1234567890abcdef"}


class FakeClient:
    def __init__(self) -> None:
        self.replies: list[str | Exception] = []
        self.requests: list[CompletionRequest] = []
        self.route = "SQL"
        self.routing: list[CompletionRequest] = []

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        usage = Usage(prompt_tokens=10, completion_tokens=5, total_tokens=15)
        if request.messages[0].content.startswith("Choose how to answer"):
            self.routing.append(request)
            return CompletionResponse(content=self.route, model="m", usage=usage)
        self.requests.append(request)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return CompletionResponse(content=reply, model="m", finish_reason="stop", usage=usage)


@pytest.fixture
def fake(client: TestClient) -> Iterator[FakeClient]:
    instance = FakeClient()
    settings = Settings(_env_file=None, key_storage_mode="browser")
    app.dependency_overrides[get_llm_client] = lambda: instance
    app.dependency_overrides[get_settings] = lambda: settings
    yield instance
    app.dependency_overrides.pop(get_llm_client, None)
    app.dependency_overrides.pop(get_settings, None)


def sign_up(client: TestClient, email: str) -> dict[str, str]:
    response = client.post(
        "/api/v1/auth/register", json={"email": email, "password": "a-strong-password"}
    )
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def upload(client: TestClient, headers: dict[str, str]) -> str:
    response = client.post(
        "/api/v1/datasets", headers=headers, files={"file": ("s.csv", CSV, "text/csv")}
    )
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


def ask(
    client: TestClient,
    headers: dict[str, str],
    dataset_id: str,
    conversation_id: str | None = None,
    **extra: Any,
) -> list[tuple[str, dict[str, Any]]]:
    response = client.post(
        f"/api/v1/datasets/{dataset_id}/ask",
        headers=headers,
        json={
            "question": "Total by region?",
            "provider": PROVIDER,
            "conversation_id": conversation_id,
            **extra,
        },
    )
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/event-stream")
    events = []
    for block in response.text.strip().split("\n\n"):
        name, data = block.split("\n", 1)
        events.append((name.removeprefix("event: "), json.loads(data.removeprefix("data: "))))
    return events


def test_streams_every_step_and_records_usage(client: TestClient, fake: FakeClient) -> None:
    headers = sign_up(client, "a@example.com")
    dataset_id = upload(client, headers)
    fake.replies = [
        f"```sql\n{SQL}\n```",
        "North has 15 and **south has 30**, 66.7%.\n\nNext:\n- Which months?",
    ]

    events = ask(client, headers, dataset_id)

    assert [data.get("stage", name) for name, data in events] == [
        "conversation",
        "planning",
        "writing_sql",
        "running",
        "sql",
        "result",
        "chart",
        "assumptions",
        "explaining",
        "answer",
        "done",
    ]
    by_name = dict(events)
    assert by_name["result"]["rows"] == [["south", 30], ["north", 15]]
    assert by_name["chart"]["kind"] == "bar"
    assert by_name["answer"] == {
        "text": "North has 15 and **south has 30**, 66.7%.",
        "from_model": True,
        "follow_ups": ["Which months?"],
    }
    assert by_name["done"]["total_tokens"] == 45
    assert client.get("/api/v1/usage/summary", headers=headers).json()["totals"]["calls"] == 3


@pytest.mark.parametrize(
    ("reply", "code"),
    [
        ("```sql\nSELECT * FROM read_csv('/etc/passwd')\n```", "invalid_sql"),
        ("I am not sure.", "no_sql"),
        (RuntimeError("secret detail"), "internal_error"),
    ],
)
def test_ends_with_a_safe_error(
    client: TestClient, fake: FakeClient, reply: str | Exception, code: str
) -> None:
    headers = sign_up(client, "a@example.com")
    dataset_id = upload(client, headers)
    fake.replies = [reply] * 3

    name, data = ask(client, headers, dataset_id)[-1]

    assert (name, data["code"]) == ("error", code)
    assert "secret detail" not in data["message"]


def test_reports_a_provider_failure(client: TestClient, fake: FakeClient) -> None:
    headers = sign_up(client, "a@example.com")
    dataset_id = upload(client, headers)
    fake.replies = [LLMAuthenticationError()]

    events = ask(client, headers, dataset_id)

    assert events[-1][0] == "error"
    assert PROVIDER["api_key"] not in json.dumps(events)


def test_other_users_cannot_ask(client: TestClient, fake: FakeClient) -> None:
    dataset_id = upload(client, sign_up(client, "a@example.com"))

    response = client.post(
        f"/api/v1/datasets/{dataset_id}/ask",
        headers=sign_up(client, "b@example.com"),
        json={"question": "Total?", "provider": PROVIDER},
    )

    assert response.status_code == 404
    assert not fake.requests


def test_repairs_a_failed_query(client: TestClient, fake: FakeClient) -> None:
    headers = sign_up(client, "a@example.com")
    dataset_id = upload(client, headers)
    bad = "```sql\nSELECT regin FROM dataset\n```"
    fake.replies = [bad, f"```sql\n{SQL}\n```", "South has 30."]

    events = ask(client, headers, dataset_id)

    assert "fixing" in [data.get("stage") for _, data in events]
    assert events[-1][0] == "done"
    assert "regin" in fake.requests[1].messages[-1].content
    assert client.get("/api/v1/usage/summary", headers=headers).json()["totals"]["calls"] == 4


@pytest.mark.parametrize("second", ["same", "broken"])
def test_keeps_an_empty_result_after_one_retry(
    client: TestClient, fake: FakeClient, second: str
) -> None:
    headers = sign_up(client, "a@example.com")
    dataset_id = upload(client, headers)
    empty = "```sql\nSELECT region FROM dataset WHERE region = 'west'\n```"
    fake.replies = [empty, empty if second == "same" else "no query"]

    by_name = dict(ask(client, headers, dataset_id))

    assert by_name["result"]["rows"] == []
    assert by_name["answer"]["text"].startswith("No rows matched this question.")
    assert len(fake.requests) == 2


FALLBACK = {"provider": "openai", "model": "big-model", "api_key": "sk-fallbackKey1234567890abcdef"}


def test_the_fallback_model_takes_over_when_the_first_one_fails(
    client: TestClient, fake: FakeClient
) -> None:
    headers = sign_up(client, "a@example.com")
    dataset_id = upload(client, headers)
    fake.replies = ["no idea"] * 3 + [f"```sql\n{SQL}\n```", "South has 30."]

    events = ask(client, headers, dataset_id, fallback=FALLBACK)

    assert "escalating" in [data.get("stage") for _, data in events]
    assert dict(events)["result"]["rows"] == [["south", 30], ["north", 15]]
    assert dict(events)["done"]["total_tokens"] == 90
    models = [request.config.model for request in fake.requests]
    assert models == ["groq/test-model"] * 3 + ["openai/big-model"] * 2
    assert FALLBACK["api_key"] not in json.dumps(events)


def test_the_fallback_model_is_not_asked_when_the_first_one_answers(
    client: TestClient, fake: FakeClient
) -> None:
    headers = sign_up(client, "a@example.com")
    dataset_id = upload(client, headers)
    fake.replies = [f"```sql\n{SQL}\n```", "South has 30."]

    ask(client, headers, dataset_id, fallback=FALLBACK)

    assert {request.config.model for request in fake.requests} == {"groq/test-model"}


def test_an_unusable_fallback_is_rejected_up_front(client: TestClient, fake: FakeClient) -> None:
    headers = sign_up(client, "a@example.com")
    dataset_id = upload(client, headers)

    response = client.post(
        f"/api/v1/datasets/{dataset_id}/ask",
        headers=headers,
        json={"question": "?", "provider": PROVIDER, "fallback": {"provider": "x", "model": "y"}},
    )

    assert response.status_code == 422 and not fake.routing
