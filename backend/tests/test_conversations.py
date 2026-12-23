from fastapi.testclient import TestClient

from tests.test_ask_endpoint import SQL, FakeClient, ask, fake, sign_up, upload

__all__ = ["fake"]

REPLY = f"```sql\n{SQL}\n```"


def test_saves_the_exchange_and_uses_it_for_a_follow_up(
    client: TestClient, fake: FakeClient
) -> None:
    headers = sign_up(client, "a@example.com")
    dataset_id = upload(client, headers)
    fake.replies = [REPLY, "South has 30.", REPLY, "North has 15."]

    conversation_id = ask(client, headers, dataset_id)[0][1]["id"]
    ask(client, headers, dataset_id, conversation_id)

    follow_up = fake.requests[2].messages
    assert [m.role for m in follow_up] == ["system", "user", "assistant", "user"]
    assert "Total by region?" in follow_up[1].content and "SUM" in follow_up[2].content

    url = f"/api/v1/conversations/{conversation_id}"
    messages = client.get(url, headers=headers).json()["messages"]
    assert [m["role"] for m in messages] == ["user", "assistant", "user", "assistant"]
    assert messages[1]["content"] == "South has 30."
    assert messages[1]["result_metadata"]["chart"]["kind"] == "bar"
    listed = client.get("/api/v1/conversations", headers=headers).json()
    assert listed["total"] == 1 and listed["items"][0]["title"] == "Total by region?"


def test_failed_turns_are_saved_but_not_repeated_to_the_model(
    client: TestClient, fake: FakeClient
) -> None:
    headers = sign_up(client, "a@example.com")
    dataset_id = upload(client, headers)
    bad = "```sql\nSELECT missing FROM dataset\n```"
    fake.replies = [bad, bad, bad, REPLY, "South has 30."]

    conversation_id = ask(client, headers, dataset_id)[0][1]["id"]
    ask(client, headers, dataset_id, conversation_id)

    assert len(fake.requests[3].messages) == 2
    url = f"/api/v1/conversations/{conversation_id}"
    first_reply = client.get(url, headers=headers).json()["messages"][1]
    assert first_reply["result_metadata"]["error"] == "invalid_sql"
    assert "trace" not in first_reply["result_metadata"]
    assert len(first_reply["result_metadata"]["attempts"]) == 3


def test_conversations_are_private_and_can_be_deleted(client: TestClient, fake: FakeClient) -> None:
    owner = sign_up(client, "a@example.com")
    dataset_id = upload(client, owner)
    fake.replies = [REPLY, "South has 30."]
    conversation_id = ask(client, owner, dataset_id)[0][1]["id"]
    url = f"/api/v1/conversations/{conversation_id}"
    other = sign_up(client, "b@example.com")

    assert client.get(url, headers=other).status_code == 404
    assert client.delete(url, headers=other).status_code == 404
    assert client.get("/api/v1/conversations", headers=other).json()["total"] == 0
    assert client.delete(url, headers=owner).status_code == 204
    assert client.get(url, headers=owner).status_code == 404
    assert client.get("/api/v1/usage/summary", headers=owner).json()["totals"]["calls"] == 3
