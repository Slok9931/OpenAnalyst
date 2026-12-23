import pytest
from fastapi.testclient import TestClient

from app.api.v1 import ask as ask_module
from app.core.config import Settings, get_settings
from app.llm.router import parse_route
from app.main import app
from app.sandbox.executor import SandboxOutput
from tests.test_ask_endpoint import SQL, FakeClient, ask, fake, sign_up, upload

__all__ = ["fake"]


@pytest.mark.parametrize(
    ("reply", "python", "clarify", "kind"),
    [
        ("SQL", True, True, "sql"),
        ("PYTHON", True, True, "python"),
        ("PYTHON", False, True, "sql"),
        ("CLARIFY: Which period?", True, True, "clarify"),
        ("CLARIFY: Which period?", True, False, "sql"),
        ("I would use PYTHON", True, True, "sql"),
    ],
)
def test_parses_the_route(reply: str, python: bool, clarify: bool, kind: str) -> None:
    assert parse_route(reply, allow_python=python, allow_clarify=clarify).kind == kind


def test_asks_once_then_answers_with_the_whole_question(
    client: TestClient, fake: FakeClient
) -> None:
    headers = sign_up(client, "a@example.com")
    dataset_id = upload(client, headers)
    fake.route = "CLARIFY: By which measure?"

    first = ask(client, headers, dataset_id)
    conversation_id = first[0][1]["id"]
    assert dict(first)["answer"]["text"] == "By which measure?" and not fake.requests

    fake.replies = [f"```sql\n{SQL}\n```", "South has 30."]
    assert ask(client, headers, dataset_id, conversation_id)[-1][0] == "done"

    prompt = fake.requests[0].messages[-1].content
    assert "Total by region?" in prompt and "By which measure?" in prompt


def test_runs_python_in_the_sandbox(
    client: TestClient, fake: FakeClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = Settings(_env_file=None, key_storage_mode="browser", python_analysis_enabled=True)
    app.dependency_overrides[get_settings] = lambda: settings
    output = SandboxOutput(tables=[], charts=[], texts=["Forecast is 12."])
    monkeypatch.setattr(ask_module, "run_python", lambda code, path: output)
    headers = sign_up(client, "a@example.com")
    dataset_id = upload(client, headers)
    fake.route = "PYTHON"
    fake.replies = ["```python\nshow_text('x')\n```"]

    events = dict(ask(client, headers, dataset_id))

    assert events["code"]["code"] == "show_text('x')"
    assert events["answer"]["text"] == "Forecast is 12."
    assert "sql" not in events
