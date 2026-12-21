from fastapi.testclient import TestClient

from tests.test_dataset_endpoints import register_user, upload_csv


def test_charts_return_histograms_and_correlation_for_the_owner_only(client: TestClient) -> None:
    owner = register_user(client, "charts-owner@example.com")
    other = register_user(client, "charts-other@example.com")
    rows = "".join(f"{i},{i * 2},7,x\n" for i in range(1, 11))
    uploaded = upload_csv(client, owner, "n.csv", f"a,b,constant,label\n{rows}".encode())
    url = f"/api/v1/datasets/{uploaded['id']}/charts"

    response = client.get(url, headers={"Authorization": f"Bearer {owner}"})

    assert response.status_code == 200, response.text
    body = response.json()
    histograms = {item["name"]: item["bins"] for item in body["histograms"]}
    assert set(histograms) == {"a", "b", "constant"}
    assert sum(item["count"] for item in histograms["a"]) == 10
    assert len(histograms["constant"]) == 1
    assert body["correlation"] == {"columns": ["a", "b"], "matrix": [[1.0, 1.0], [1.0, 1.0]]}
    assert client.get(url, headers={"Authorization": f"Bearer {other}"}).status_code == 404
