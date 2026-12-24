import asyncio

import httpx
import pytest
from fastapi.testclient import TestClient

from app.api.v1 import providers
from app.llm import ollama
from app.llm.ollama import InstalledModel, check_ollama, recommend
from tests.test_ask_endpoint import sign_up

BASE = "http://localhost:11434"
URL = "/api/v1/providers/ollama/status"


def check(handler) -> ollama.OllamaStatus:  # type: ignore[no-untyped-def]
    return asyncio.run(check_ollama(BASE, httpx.MockTransport(handler)))


def test_lists_installed_models() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert str(request.url) == f"{BASE}/api/tags"
        models = [{"name": "qwen2.5-coder:3b", "size": 1930000000, "details": {"family": "q"}}]
        return httpx.Response(200, json={"models": models})

    status = check(handler)

    assert status.reachable
    assert status.installed == [InstalledModel(name="qwen2.5-coder:3b", size=1930000000)]
    assert [m.name for m in status.recommended if m.installed] == ["qwen2.5-coder:3b"]


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(500),
        httpx.Response(302, headers={"location": "http://elsewhere"}),
        httpx.Response(200, text="<html>not ollama</html>"),
        httpx.Response(200, json=["not", "ollama"]),
        httpx.ConnectError("refused"),
    ],
)
def test_anything_else_is_not_reachable(response: httpx.Response | Exception) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if isinstance(response, Exception):
            raise response
        return response

    status = check(handler)
    assert not status.reachable and status.installed == [] and len(status.recommended) == 3


@pytest.mark.parametrize(
    ("memory", "name"),
    [(None, "qwen2.5-coder:3b"), (8.0, "qwen2.5-coder:3b"), (15.6, "qwen2.5-coder:7b")],
)
def test_suggests_a_model_that_fits(memory: float | None, name: str) -> None:
    assert [model.name for model in recommend([], memory) if model.suggested] == [name]


def test_endpoint(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    asked = []

    async def fake_check(api_base: str) -> ollama.OllamaStatus:
        asked.append(api_base)
        return ollama.OllamaStatus(reachable=True)

    monkeypatch.setattr(providers, "check_ollama", fake_check)
    headers = sign_up(client, "a@example.com")

    assert client.get(URL).status_code == 401
    assert client.get(URL, headers=headers).json()["reachable"] is True
    params = {"api_base": "http://host.docker.internal:11434"}
    client.get(URL, headers=headers, params=params)
    assert asked == [BASE, params["api_base"]]
    bad = client.get(URL, headers=headers, params={"api_base": "file:///etc/passwd"})
    assert bad.status_code == 422
