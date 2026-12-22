from fastapi.testclient import TestClient

from tests.test_ask_endpoint import SQL, sign_up, upload


def test_runs_edited_sql_with_the_same_checks(client: TestClient) -> None:
    headers = sign_up(client, "a@example.com")
    url = f"/api/v1/datasets/{upload(client, headers)}/query"

    good = client.post(url, headers=headers, json={"sql": SQL})
    bad = client.post(url, headers=headers, json={"sql": "DROP TABLE dataset"})
    other = client.post(url, headers=sign_up(client, "b@example.com"), json={"sql": SQL})

    assert good.json()["chart"]["kind"] == "bar"
    assert (bad.status_code, other.status_code) == (422, 404)
