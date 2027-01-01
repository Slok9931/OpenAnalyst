from pathlib import Path
from uuid import UUID, uuid4

import duckdb
import pytest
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


def upload_csv(client: TestClient, token: str, filename: str, content: bytes) -> dict[str, object]:
    response = client.post(
        "/api/v1/datasets",
        headers={"Authorization": f"Bearer {token}"},
        files={"file": (filename, content, "text/csv")},
    )
    assert response.status_code == 201, response.text
    return dict(response.json())


def test_get_dataset_returns_metadata_and_annotations_with_ownership_checks(
    client: TestClient,
) -> None:
    owner_token = register_user(client, "detail-owner@example.com")
    other_token = register_user(client, "detail-other@example.com")
    uploaded = upload_csv(
        client,
        owner_token,
        "orders.csv",
        b"order_date,region,amount\n2025-01-01,North,10.5\n",
    )
    dataset_id = str(uploaded["id"])
    owner_headers = {"Authorization": f"Bearer {owner_token}"}

    client.patch(
        f"/api/v1/datasets/{dataset_id}/columns",
        headers=owner_headers,
        json={
            "descriptions": {"amount": "Order amount in USD"},
            "metrics": {"total_sales": "SUM(amount)"},
        },
    )

    detail = client.get(f"/api/v1/datasets/{dataset_id}", headers=owner_headers)
    assert detail.status_code == 200, detail.text
    payload = detail.json()
    assert payload["id"] == dataset_id
    assert payload["name"] == "orders"
    assert payload["original_filename"] == "orders.csv"
    assert payload["row_count"] == 1
    assert payload["column_count"] == 3
    assert payload["has_profile"] is True
    assert payload["descriptions"] == {"amount": "Order amount in USD"}
    assert payload["metrics"] == {"total_sales": "SUM(amount)"}
    assert "storage_path" not in payload
    assert "profile" not in payload

    assert client.get(f"/api/v1/datasets/{dataset_id}").status_code == 401
    assert (
        client.get(
            f"/api/v1/datasets/{dataset_id}",
            headers={"Authorization": f"Bearer {other_token}"},
        ).status_code
        == 404
    )
    assert client.get(f"/api/v1/datasets/{uuid4()}", headers=owner_headers).status_code == 404


def test_upload_tsv_shows_its_columns_and_rows(client: TestClient) -> None:
    token = register_user(client, "tsv@example.com")
    headers = {"Authorization": f"Bearer {token}"}
    content = b"order_id\tplace\ttotal\n1\tParis, France\t12.5\n2\tRome, Italy\t4.0\n"

    response = client.post(
        "/api/v1/datasets",
        headers=headers,
        files={"file": ("orders.tsv", content, "text/tab-separated-values")},
    )

    assert response.status_code == 201, response.text
    assert response.json()["name"] == "orders"
    assert response.json()["file_format"] == "tsv"
    preview = client.get(f"/api/v1/datasets/{response.json()['id']}/preview", headers=headers)
    assert preview.status_code == 200, preview.text
    assert [column["name"] for column in preview.json()["columns"]] == [
        "order_id",
        "place",
        "total",
    ]
    assert preview.json()["rows"] == [
        {"order_id": 1, "place": "Paris, France", "total": 12.5},
        {"order_id": 2, "place": "Rome, Italy", "total": 4.0},
    ]


def test_upload_single_column_tsv_preserves_commas(client: TestClient) -> None:
    token = register_user(client, "single-column-tsv@example.com")
    headers = {"Authorization": f"Bearer {token}"}
    content = b"place\nParis, France\nRome, Italy\n"

    response = client.post(
        "/api/v1/datasets",
        headers=headers,
        files={"file": ("places.tsv", content, "text/tab-separated-values")},
    )

    assert response.status_code == 201, response.text
    payload = response.json()
    assert payload["file_format"] == "tsv"
    assert payload["row_count"] == 2
    assert payload["column_count"] == 1

    preview = client.get(f"/api/v1/datasets/{payload['id']}/preview", headers=headers)
    assert preview.status_code == 200, preview.text
    assert [column["name"] for column in preview.json()["columns"]] == ["place"]
    assert preview.json()["rows"] == [{"place": "Paris, France"}, {"place": "Rome, Italy"}]


def test_upload_rejects_a_binary_file_named_tsv(client: TestClient) -> None:
    token = register_user(client, "binary-tsv@example.com")

    response = client.post(
        "/api/v1/datasets",
        headers={"Authorization": f"Bearer {token}"},
        files={"file": ("fake.tsv", bytes(range(256)), "text/tab-separated-values")},
    )

    assert response.status_code == 415
    assert response.json()["error"]["message"] == "Invalid TSV file"


@pytest.mark.parametrize(
    ("extension", "content_type"),
    [(".jsonl", "application/jsonl"), (".ndjson", "application/x-ndjson")],
)
def test_upload_json_lines_shows_its_columns_and_rows(
    client: TestClient, extension: str, content_type: str
) -> None:
    token = register_user(client, f"upload{extension[1:]}@example.com")
    headers = {"Authorization": f"Bearer {token}"}
    content = b'{"order_id":1,"place":"Paris, France","total":12.5}\n{"order_id":2,"place":"Rome, Italy","total":4.0}\n'

    response = client.post(
        "/api/v1/datasets",
        headers=headers,
        files={"file": (f"orders{extension}", content, content_type)},
    )

    assert response.status_code == 201, response.text
    assert response.json()["name"] == "orders"
    assert response.json()["file_format"] == extension[1:]
    preview = client.get(f"/api/v1/datasets/{response.json()['id']}/preview", headers=headers)
    assert preview.status_code == 200, preview.text
    assert [column["name"] for column in preview.json()["columns"]] == [
        "order_id",
        "place",
        "total",
    ]
    assert preview.json()["rows"] == [
        {"order_id": 1, "place": "Paris, France", "total": 12.5},
        {"order_id": 2, "place": "Rome, Italy", "total": 4.0},
    ]


@pytest.mark.parametrize(
    ("extension", "content_type"),
    [(".jsonl", "application/jsonl"), (".ndjson", "application/x-ndjson")],
)
@pytest.mark.parametrize("content", [b"not json at all\n", bytes(range(256))])
def test_upload_rejects_non_json_content_with_json_lines_extension(
    client: TestClient, extension: str, content_type: str, content: bytes
) -> None:
    token = register_user(client, f"reject{extension[1:]}@example.com")

    response = client.post(
        "/api/v1/datasets",
        headers={"Authorization": f"Bearer {token}"},
        files={"file": (f"fake{extension}", content, content_type)},
    )

    assert response.status_code == 415
    assert response.json()["error"]["message"] == "Invalid JSON file"


def test_delete_dataset_removes_db_record_and_parquet_file(
    client: TestClient, tmp_path: Path
) -> None:
    owner_token = register_user(client, "delete-owner@example.com")
    other_token = register_user(client, "delete-other@example.com")
    uploaded = upload_csv(client, owner_token, "temp.csv", b"id,val\n1,10\n2,20\n")
    dataset_id = str(uploaded["id"])
    owner_headers = {"Authorization": f"Bearer {owner_token}"}

    parquet_files = list((tmp_path / "uploads").glob("*.parquet"))
    assert len(parquet_files) == 1

    assert client.delete(f"/api/v1/datasets/{dataset_id}").status_code == 401
    assert (
        client.delete(
            f"/api/v1/datasets/{dataset_id}",
            headers={"Authorization": f"Bearer {other_token}"},
        ).status_code
        == 404
    )
    assert len(list((tmp_path / "uploads").glob("*.parquet"))) == 1

    deleted = client.delete(f"/api/v1/datasets/{dataset_id}", headers=owner_headers)
    assert deleted.status_code == 204
    assert list((tmp_path / "uploads").glob("*.parquet")) == []
    assert client.get(f"/api/v1/datasets/{dataset_id}", headers=owner_headers).status_code == 404
    assert client.delete(f"/api/v1/datasets/{dataset_id}", headers=owner_headers).status_code == 404


def test_delete_dataset_succeeds_even_if_file_is_already_missing(
    client: TestClient, tmp_path: Path
) -> None:
    token = register_user(client, "missing-file-delete@example.com")
    uploaded = upload_csv(client, token, "gone.csv", b"id\n1\n")
    dataset_id = str(uploaded["id"])
    for path in (tmp_path / "uploads").glob("*.parquet"):
        path.unlink()

    deleted = client.delete(
        f"/api/v1/datasets/{dataset_id}",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert deleted.status_code == 204


def test_preview_dataset_paginates_and_handles_special_types(
    client: TestClient, tmp_path: Path
) -> None:
    token = register_user(client, "preview-user@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    parquet_src = tmp_path / "rich.parquet"
    connection = duckdb.connect()
    connection.execute(
        f"""
        COPY (
            SELECT
                i AS id,
                DATE '2025-01-01' + CAST(i AS INTEGER) AS day,
                CASE WHEN i = 2 THEN 'NaN'::DOUBLE ELSE i * 1.5 END AS reading,
                [i, i + 1] AS pair
            FROM range(1, 6) AS r(i)
        ) TO '{parquet_src}' (FORMAT PARQUET)
        """
    )
    connection.close()

    upload_resp = client.post(
        "/api/v1/datasets",
        headers=headers,
        files={
            "file": ("rich.parquet", parquet_src.read_bytes(), "application/vnd.apache.parquet")
        },
    )
    assert upload_resp.status_code == 201, upload_resp.text
    dataset_id = str(upload_resp.json()["id"])

    page1 = client.get(f"/api/v1/datasets/{dataset_id}/preview?limit=2&offset=0", headers=headers)
    assert page1.status_code == 200, page1.text
    p1 = page1.json()
    assert p1["dataset_id"] == dataset_id
    assert p1["total_rows"] == 5
    assert p1["limit"] == 2
    assert p1["offset"] == 0
    assert [col["name"] for col in p1["columns"]] == ["id", "day", "reading", "pair"]
    assert p1["rows"] == [
        {"id": 1, "day": "2025-01-02", "reading": 1.5, "pair": [1, 2]},
        {"id": 2, "day": "2025-01-03", "reading": None, "pair": [2, 3]},
    ]

    page3 = client.get(f"/api/v1/datasets/{dataset_id}/preview?limit=2&offset=4", headers=headers)
    assert page3.status_code == 200
    assert len(page3.json()["rows"]) == 1
    assert page3.json()["rows"][0]["id"] == 5

    beyond = client.get(f"/api/v1/datasets/{dataset_id}/preview?limit=2&offset=10", headers=headers)
    assert beyond.status_code == 200
    assert beyond.json()["rows"] == []
    assert len(beyond.json()["columns"]) == 4

    for bad_query in ("limit=0", "limit=201", "offset=-1"):
        assert (
            client.get(
                f"/api/v1/datasets/{dataset_id}/preview?{bad_query}", headers=headers
            ).status_code
            == 422
        )

    assert client.get(f"/api/v1/datasets/{dataset_id}/preview").status_code == 401


def test_get_dataset_profile_returns_stored_profile_checks_and_annotations(
    client: TestClient,
) -> None:
    token = register_user(client, "profile-endpoint@example.com")
    headers = {"Authorization": f"Bearer {token}"}
    uploaded = upload_csv(
        client,
        token,
        "sales.csv",
        b"region,amount\nNorth,10\nNorth,10\nSouth,25\n",
    )
    dataset_id = str(uploaded["id"])

    client.patch(
        f"/api/v1/datasets/{dataset_id}/columns",
        headers=headers,
        json={
            "descriptions": {"region": "Sales region"},
            "metrics": {"revenue": "SUM(amount)"},
        },
    )

    resp = client.get(f"/api/v1/datasets/{dataset_id}/profile", headers=headers)
    assert resp.status_code == 200, resp.text
    payload = resp.json()
    assert payload["dataset_id"] == dataset_id
    assert payload["row_count"] == 3
    assert payload["column_count"] == 2
    assert [col["name"] for col in payload["columns"]] == ["region", "amount"]
    assert payload["checks"]["duplicate_row_count"] == 1
    assert payload["descriptions"] == {"region": "Sales region"}
    assert payload["metrics"] == {"revenue": "SUM(amount)"}


def test_get_dataset_profile_recomputes_when_missing_and_handles_failure(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = register_user(client, "lazy-profile@example.com")
    headers = {"Authorization": f"Bearer {token}"}
    uploaded = upload_csv(client, token, "orders.csv", b"id,total\n1,5\n2,10\n")
    dataset_id = str(uploaded["id"])

    session = next(app.dependency_overrides[get_db]())
    try:
        dataset = session.get(Dataset, UUID(dataset_id))
        assert dataset is not None
        dataset.profile = None
        session.commit()
    finally:
        session.close()

    monkeypatch.setattr("app.api.v1.datasets.build_profile_with_checks", lambda _path: None)
    unavailable = client.get(f"/api/v1/datasets/{dataset_id}/profile", headers=headers)
    assert unavailable.status_code == 503

    monkeypatch.undo()
    recomputed = client.get(f"/api/v1/datasets/{dataset_id}/profile", headers=headers)
    assert recomputed.status_code == 200
    assert recomputed.json()["row_count"] == 2
    assert len(recomputed.json()["columns"]) == 2
