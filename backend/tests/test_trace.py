import json

from fastapi.testclient import TestClient

from app.core.logging_config import redact_secrets
from tests.test_ask_endpoint import PROVIDER, SQL, FakeClient, ask, fake, sign_up, upload

__all__ = ["fake"]


def test_records_a_private_redacted_trace(client: TestClient, fake: FakeClient) -> None:
    headers = sign_up(client, "a@example.com")
    dataset_id = upload(client, headers)
    bad = f"```sql\nSELECT regin FROM dataset -- {PROVIDER['api_key']}\n```"
    fake.replies = [bad, f"```sql\n{SQL}\n```", "South has 30."]
    conversation_id = ask(client, headers, dataset_id)[0][1]["id"]
    url = f"/api/v1/conversations/{conversation_id}"
    message_id = client.get(url, headers=headers).json()["messages"][1]["id"]

    trace = client.get(f"{url}/messages/{message_id}/trace", headers=headers).json()

    assert [call["purpose"] for call in trace["calls"]] == [
        "routing",
        "sql_generation",
        "sql_repair",
        "explanation",
    ]
    assert [a["outcome"] for a in trace["attempts"]] == ["error", "ok"]
    assert trace["stages"][0]["stage"] == "planning"
    assert trace["calls"][1]["prompt_tokens"] == 10
    assert PROVIDER["api_key"] not in json.dumps(trace)

    other = sign_up(client, "b@example.com")
    assert client.get(f"{url}/messages/{message_id}/trace", headers=other).status_code == 404


def test_redacts_groq_keys() -> None:
    assert "gsk_" not in redact_secrets(f"failed with {PROVIDER['api_key']}")
