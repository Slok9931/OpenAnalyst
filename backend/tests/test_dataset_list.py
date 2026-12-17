from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi.testclient import TestClient

from app.core.database import get_db
from app.main import app
from app.models import Dataset


def register_user(client: TestClient, email: str) -> str:
    response = client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "a-strong-password"},
    )
    assert response.status_code == 201, response.text
    return str(response.json()["access_token"])


def upload_csv(client: TestClient, token: str, filename: str, rows: str) -> dict[str, object]:
    response = client.post(
        "/api/v1/datasets",
        headers={"Authorization": f"Bearer {token}"},
        files={"file": (filename, rows.encode(), "text/csv")},
    )
    assert response.status_code == 201, response.text
    return dict(response.json())


def test_list_datasets_requires_authentication(client: TestClient) -> None:
    response = client.get("/api/v1/datasets")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"


def test_list_datasets_returns_empty_for_new_user(client: TestClient) -> None:
    token = register_user(client, "empty-list@example.com")

    response = client.get("/api/v1/datasets", headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 200
    assert response.json() == {"items": [], "total": 0, "limit": 50, "offset": 0}


def test_list_datasets_returns_only_owned_datasets_newest_first(client: TestClient) -> None:
    owner_token = register_user(client, "list-owner@example.com")
    other_token = register_user(client, "list-other@example.com")

    first = upload_csv(client, owner_token, "first.csv", "id,val\n1,10\n")
    second = upload_csv(client, owner_token, "second.csv", "id,val\n1,10\n2,20\n")
    upload_csv(client, other_token, "secret.csv", "id,val\n9,99\n")

    # Ensure distinct created_at timestamps to verify newest-first ordering deterministically.
    session = next(app.dependency_overrides[get_db]())
    try:
        d1 = session.get(Dataset, UUID(str(first["id"])))
        d2 = session.get(Dataset, UUID(str(second["id"])))
        assert d1 is not None and d2 is not None
        base_time = datetime(2026, 1, 1, tzinfo=UTC)
        d1.created_at = base_time
        d2.created_at = base_time + timedelta(minutes=5)
        session.commit()
    finally:
        session.close()

    response = client.get("/api/v1/datasets", headers={"Authorization": f"Bearer {owner_token}"})

    assert response.status_code == 200, response.text
    payload = response.json()
    assert payload["total"] == 2
    assert payload["limit"] == 50
    assert payload["offset"] == 0
    items = payload["items"]
    assert [item["id"] for item in items] == [second["id"], first["id"]]
    assert items[0]["original_filename"] == "second.csv"
    assert items[0]["row_count"] == 2
    assert items[0]["column_count"] == 2
    assert items[0]["has_profile"] is True
    assert "storage_path" not in items[0]
    assert "profile" not in items[0]


def test_list_datasets_supports_pagination_and_validates_bounds(client: TestClient) -> None:
    token = register_user(client, "paged-list@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    created_ids = [
        str(upload_csv(client, token, f"file_{i}.csv", f"id\n{i}\n")["id"]) for i in range(3)
    ]
    session = next(app.dependency_overrides[get_db]())
    try:
        base_time = datetime(2026, 1, 1, tzinfo=UTC)
        for index, dataset_id in enumerate(created_ids):
            dataset = session.get(Dataset, UUID(dataset_id))
            assert dataset is not None
            dataset.created_at = base_time + timedelta(minutes=index)
        session.commit()
    finally:
        session.close()

    page1 = client.get("/api/v1/datasets?limit=2&offset=0", headers=headers)
    assert page1.status_code == 200
    assert page1.json()["total"] == 3
    assert [item["id"] for item in page1.json()["items"]] == [created_ids[2], created_ids[1]]

    page2 = client.get("/api/v1/datasets?limit=2&offset=2", headers=headers)
    assert page2.status_code == 200
    assert page2.json()["total"] == 3
    assert [item["id"] for item in page2.json()["items"]] == [created_ids[0]]

    for bad_query in ("limit=0", "limit=201", "offset=-1"):
        bad = client.get(f"/api/v1/datasets?{bad_query}", headers=headers)
        assert bad.status_code == 422
