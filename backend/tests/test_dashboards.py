from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.test_ask_endpoint import SQL, sign_up, upload

URL = "/api/v1/dashboards"


def create(client: TestClient, headers: dict[str, str], name: str = "Sales") -> str:
    response = client.post(URL, headers=headers, json={"name": name})
    assert response.status_code == 201, response.text
    return f"{URL}/{response.json()['id']}"


def pin(client: TestClient, headers: dict[str, str], url: str, dataset: str, **extra: Any) -> Any:
    body = {"dataset_id": dataset, "title": "By region", "sql": SQL, **extra}
    return client.post(f"{url}/items", headers=headers, json=body)


def test_charts_are_pinned_arranged_and_removed(client: TestClient) -> None:
    headers = sign_up(client, "a@example.com")
    dataset = upload(client, headers)
    url = create(client, headers)
    pin(client, headers, url, dataset, note="South leads.")
    board = pin(client, headers, url, dataset, title="Count", sql="SELECT COUNT(*) FROM dataset")
    first, second = board.json()["items"]
    assert first["chart"]["kind"] == "bar" and first["note"] == "South leads."
    assert second["chart"]["kpi"]["value"] == 3

    layout = [
        {"id": second["id"], "title": "Orders", "width": 2},
        {"id": first["id"], "title": "By region", "width": 1},
    ]
    client.patch(url, headers=headers, json={"name": "Q1", "items": layout})

    saved = client.get(url, headers=headers).json()
    assert saved["name"] == "Q1"
    assert [(i["title"], i["width"]) for i in saved["items"]] == [("Orders", 2), ("By region", 1)]
    listed = client.get(URL, headers=headers).json()["items"][0]
    assert listed["item_count"] == 2
    assert [chart["title"] for chart in listed["charts"]] == [
        item["title"]
        for item in client.get(f"{URL}/{listed['id']}", headers=headers).json()["items"]
    ]

    left = client.delete(f"{url}/items/{second['id']}", headers=headers).json()
    assert [item["title"] for item in left["items"]] == ["By region"]
    stale = client.patch(url, headers=headers, json={"items": layout})
    assert stale.status_code == 409
    assert client.delete(url, headers=headers).status_code == 204
    assert client.get(url, headers=headers).status_code == 404


def test_refresh_follows_the_data_and_keeps_the_last_result_on_failure(client: TestClient) -> None:
    headers = sign_up(client, "a@example.com")
    dataset = upload(client, headers)
    url = create(client, headers)
    pin(
        client,
        headers,
        url,
        dataset,
        title="Rows",
        sql="SELECT COUNT(*) AS n FROM dataset",
        note="3",
    )
    pin(client, headers, url, dataset, title="Regions", note="Still true")
    steps = [
        {"operation": "fill_missing", "column": "region", "method": "mode"},
        {"operation": "drop_column", "column": "region"},
        {"operation": "drop_duplicates"},
    ]
    client.post(f"/api/v1/datasets/{dataset}/cleaning", headers=headers, json={"steps": steps})

    rows, regions = client.post(f"{url}/refresh", headers=headers).json()["items"]

    assert rows["result"]["rows"] == [[3]] and rows["note"] == "3" and rows["error"] is None
    assert "region" in regions["error"] and regions["result"]["rows"] == [
        ["south", 30],
        ["north", 15],
    ]


@pytest.mark.parametrize(
    "body",
    [
        {"sql": "DROP TABLE dataset"},
        {"sql": "SELECT * FROM read_csv('/etc/passwd')"},
        {"sql": "SELECT nope FROM dataset"},
        {"title": "   "},
        {"chart": {"kind": "bar"}},
    ],
)
def test_unsafe_or_forged_pins_are_refused(client: TestClient, body: dict[str, Any]) -> None:
    headers = sign_up(client, "a@example.com")
    url = create(client, headers)

    assert pin(client, headers, url, upload(client, headers), **body).status_code == 422


def test_dashboards_are_private_and_cannot_reach_other_data(client: TestClient) -> None:
    owner, other = sign_up(client, "a@example.com"), sign_up(client, "b@example.com")
    dataset = upload(client, owner)
    url = create(client, owner)
    item = pin(client, owner, url, dataset).json()["items"][0]["id"]

    assert client.get(URL, headers=other).json()["items"] == []
    for method, path in (
        ("GET", ""),
        ("DELETE", ""),
        ("POST", "/refresh"),
        ("DELETE", f"/items/{item}"),
    ):
        assert client.request(method, f"{url}{path}", headers=other).status_code == 404
    assert client.patch(url, headers=other, json={"name": "x"}).status_code == 404
    assert pin(client, other, create(client, other), dataset).status_code == 404


def test_deleting_a_dataset_removes_its_pinned_rows(client: TestClient) -> None:
    headers = sign_up(client, "a@example.com")
    dataset, kept = upload(client, headers), upload(client, headers)
    url = create(client, headers)
    pin(client, headers, url, dataset)
    pin(client, headers, url, kept)

    client.delete(f"/api/v1/datasets/{dataset}", headers=headers)

    items = client.get(url, headers=headers).json()["items"]
    assert [item["dataset_id"] for item in items] == [kept]
