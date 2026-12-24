import asyncio
import json
from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings, get_settings
from app.llm import CompletionRequest, CompletionResponse, LLMAuthenticationError, Usage
from app.llm.factory import get_llm_client
from app.main import app
from tests.test_ask_endpoint import SQL, sign_up, upload

SAME = 'SELECT "region", SUM("amount") AS amount FROM dataset GROUP BY 1 ORDER BY 1'
WRONG = 'SELECT "region", COUNT(*) AS n FROM dataset GROUP BY 1'


class ByModel:
    """Answers by model name, and notes how many calls ran at once."""

    def __init__(self) -> None:
        self.replies: dict[str, str | Exception] = {}
        self.running = 0
        self.most = 0

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        self.running += 1
        self.most = max(self.most, self.running)
        await asyncio.sleep(0.05)
        self.running -= 1
        name = next(name for name in self.replies if name in request.config.model)
        reply = self.replies[name]
        if isinstance(reply, Exception):
            raise reply
        usage = Usage(prompt_tokens=10, completion_tokens=5, total_tokens=15)
        return CompletionResponse(content=reply, model=name, finish_reason="stop", usage=usage)


@pytest.fixture
def models(client: TestClient) -> Iterator[ByModel]:
    instance = ByModel()
    settings = Settings(_env_file=None, key_storage_mode="browser")
    app.dependency_overrides[get_llm_client] = lambda: instance
    app.dependency_overrides[get_settings] = lambda: settings
    yield instance
    app.dependency_overrides.pop(get_llm_client, None)
    app.dependency_overrides.pop(get_settings, None)


def hosted(model: str) -> dict[str, str]:
    return {"provider": "groq", "model": model, "api_key": "gsk_compareKey1234567890abcdef"}


def compare(
    client: TestClient, headers: dict[str, str], dataset: str, providers: list[dict[str, str]]
) -> tuple[dict[int, dict[str, Any]], list[list[int]]]:
    response = client.post(
        f"/api/v1/datasets/{dataset}/compare",
        headers=headers,
        json={"question": "Total by region?", "providers": providers},
    )
    assert response.status_code == 200, response.text
    events = []
    for block in response.text.strip().split("\n\n"):
        name, data = block.split("\n", 1)
        events.append((name.removeprefix("event: "), json.loads(data.removeprefix("data: "))))
    assert events[-1][0] == "agreement"
    return {d["index"]: d for name, d in events if name == "outcome"}, events[-1][1]["groups"]


def test_models_run_together_and_equal_results_are_grouped(
    client: TestClient, models: ByModel
) -> None:
    headers = sign_up(client, "a@example.com")
    dataset = upload(client, headers)
    models.replies = {"alpha": SQL, "beta": WRONG, "gamma": SAME}

    names = ["alpha", "beta", "gamma"]
    outcomes, groups = compare(client, headers, dataset, [hosted(name) for name in names])

    assert [outcomes[index]["model"] for index in range(3)] == names
    assert groups == [[0, 2], [1]]
    assert outcomes[0]["chart"]["kind"] == "bar" and outcomes[0]["row_count"] == 2
    assert outcomes[0]["total_tokens"] == 15 and outcomes[0]["latency_ms"] >= 50
    assert models.most == 3
    totals = client.get("/api/v1/usage/summary", headers=headers).json()["totals"]
    assert totals["calls"] == 3
    # Nothing but the usage is saved.
    listed = client.get(f"/api/v1/conversations?dataset_id={dataset}", headers=headers)
    assert listed.json()["items"] == []


def test_one_failure_does_not_stop_the_others(client: TestClient, models: ByModel) -> None:
    headers = sign_up(client, "a@example.com")
    dataset = upload(client, headers)
    models.replies = {
        "good": SQL,
        "denied": LLMAuthenticationError(),
        "crash": RuntimeError("secret detail"),
        "file": "SELECT * FROM read_csv('/etc/passwd')",
    }

    outcomes, groups = compare(client, headers, dataset, [hosted(name) for name in models.replies])

    assert groups == [[0]] and outcomes[0]["error"] is None
    for index in (1, 2, 3):
        assert outcomes[index]["error"] and outcomes[index]["result"] is None
    assert "secret detail" not in outcomes[2]["error"]


def test_local_models_take_turns(client: TestClient, models: ByModel) -> None:
    headers = sign_up(client, "a@example.com")
    dataset = upload(client, headers)
    models.replies = {"small": SQL, "large": SQL}

    providers = [{"provider": "ollama", "model": name} for name in models.replies]
    outcomes, groups = compare(client, headers, dataset, providers)

    assert groups == [[0, 1]] and models.most == 1
    assert outcomes[1]["cost_usd"] == 0


def test_rejects_bad_requests(client: TestClient, models: ByModel) -> None:
    headers, other = sign_up(client, "a@example.com"), sign_up(client, "b@example.com")
    url = f"/api/v1/datasets/{upload(client, headers)}/compare"
    two = [hosted("alpha"), hosted("beta")]

    def status(who: dict[str, str], question: str, providers: list[dict[str, str]]) -> int:
        body = {"question": question, "providers": providers}
        return client.post(url, headers=who, json=body).status_code

    assert status(other, "Total?", two) == 404
    assert status(headers, "Total?", two[:1]) == 422
    assert status(headers, "Total?", two * 3) == 422
    assert status(headers, "Delete all rows from the table", two) == 422
