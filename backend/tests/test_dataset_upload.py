import gzip
from io import BytesIO
from pathlib import Path

import duckdb
import pytest
from fastapi.testclient import TestClient


def get_access_token(client: TestClient) -> str:
    response = client.post(
        "/api/v1/auth/register",
        json={"email": "upload-user@example.com", "password": "a-strong-password"},
    )
    assert response.status_code == 201, response.text
    return response.json()["access_token"]


def make_xlsx() -> bytes:
    from openpyxl import Workbook

    stream = BytesIO()
    workbook = Workbook()
    worksheet = workbook.active
    worksheet.append(["order_id", "total"])
    worksheet.append([1, 12.5])
    worksheet.append([2, 4.0])
    workbook.save(stream)
    return stream.getvalue()


def make_xls() -> bytes:
    import xlwt

    stream = BytesIO()
    workbook = xlwt.Workbook()
    worksheet = workbook.add_sheet("Orders")
    for row_index, row in enumerate((("order_id", "total"), (1, 12.5), (2, 4.0))):
        for column_index, value in enumerate(row):
            worksheet.write(row_index, column_index, value)
    workbook.save(stream)
    return stream.getvalue()


def make_parquet(path: Path) -> bytes:
    connection = duckdb.connect()
    connection.execute(
        f"COPY (SELECT * FROM (VALUES (1, 12.5), (2, 4.0)) AS t(order_id, total)) "
        f"TO '{path}' (FORMAT PARQUET)"
    )
    connection.close()
    return path.read_bytes()


@pytest.mark.parametrize(
    ("filename", "content_type", "expected_format"),
    [
        ("orders.csv", "text/csv", "csv"),
        ("orders.csv.gz", "application/gzip", "csv"),
        ("orders.CSV.GZ", "application/x-gzip", "csv"),
        ("orders.csv.gz", "application/octet-stream", "csv"),
        (
            "workbook.xlsx",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            "xlsx",
        ),
        ("legacy.xls", "application/vnd.ms-excel", "xls"),
        ("records.json", "application/json", "json"),
        ("table.parquet", "application/vnd.apache.parquet", "parquet"),
    ],
)
def test_upload_supported_formats_streams_file_and_saves_metadata(
    client: TestClient,
    tmp_path: Path,
    filename: str,
    content_type: str,
    expected_format: str,
) -> None:
    if expected_format == "csv":
        contents = b"order_id,total\n1,12.5\n2,4.0\n"
    elif expected_format == "xlsx":
        contents = make_xlsx()
    elif expected_format == "xls":
        contents = make_xls()
    elif expected_format == "json":
        contents = b'[{"order_id":1,"total":12.5},{"order_id":2,"total":4.0}]'
    else:
        contents = make_parquet(tmp_path / "source.parquet")
    upload = gzip.compress(contents) if filename.lower().endswith(".gz") else contents
    token = get_access_token(client)

    response = client.post(
        "/api/v1/datasets",
        headers={"Authorization": f"Bearer {token}"},
        files={"file": (filename, upload, content_type)},
    )

    assert response.status_code == 201, response.text
    payload = response.json()
    assert payload["original_filename"] == filename
    if expected_format == "csv":
        assert payload["name"] == "orders"
    assert payload["file_format"] == expected_format
    assert payload["file_size_bytes"] == len(contents)
    assert payload["row_count"] == 2
    assert payload["column_count"] == 2
    assert "storage_path" not in payload
    stored_files = list((tmp_path / "uploads").glob("*.parquet"))
    assert len(stored_files) == 1
    connection = duckdb.connect()
    rows = connection.execute(
        f"SELECT * FROM read_parquet('{stored_files[0]}') ORDER BY order_id"
    ).fetchall()
    connection.close()
    assert rows == [(1, 12.5), (2, 4.0)]


@pytest.mark.parametrize(
    ("content", "expected_status"),
    [
        (b"not gzip", 415),
        (gzip.compress(b"id\n1\n")[:-3], 415),
        (gzip.compress(b""), 400),
        (gzip.compress(b"id\n\x01\n"), 415),
        (gzip.compress(b"x" * (1024 * 1024 + 1)), 413),
        (gzip.compress(b"x" * (1024 * 1024)) + gzip.compress(b"x"), 413),
    ],
    ids=["invalid", "truncated", "empty", "invalid-csv", "expanded-size", "multiple-members"],
)
def test_rejected_gzip_uploads_leave_no_files(
    client: TestClient, tmp_path: Path, content: bytes, expected_status: int
) -> None:
    token = get_access_token(client)
    response = client.post(
        "/api/v1/datasets",
        headers={"Authorization": f"Bearer {token}"},
        files={"file": ("orders.csv.gz", content, "application/octet-stream")},
    )
    assert response.status_code == expected_status, response.text
    assert not list((tmp_path / "uploads").glob("*"))


def test_gzip_upload_checks_compressed_size(client: TestClient, tmp_path: Path) -> None:
    from app.api.v1.datasets import get_max_upload_bytes
    from app.main import app

    data = b"id\n1\n"
    app.dependency_overrides[get_max_upload_bytes] = lambda: len(data)
    token = get_access_token(client)
    response = client.post(
        "/api/v1/datasets",
        headers={"Authorization": f"Bearer {token}"},
        files={"file": ("orders.csv.gz", gzip.compress(data), "application/gzip")},
    )
    assert response.status_code == 413
    assert not list((tmp_path / "uploads").glob("*"))


def test_upload_requires_authentication(client: TestClient) -> None:
    response = client.post(
        "/api/v1/datasets",
        files={"file": ("orders.csv", b"id\n1\n", "text/csv")},
    )

    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthorized"


def test_upload_rejects_unsupported_extension(client: TestClient) -> None:
    token = get_access_token(client)
    response = client.post(
        "/api/v1/datasets",
        headers={"Authorization": f"Bearer {token}"},
        files={"file": ("data.exe", b"not an allowed format", "application/octet-stream")},
    )

    assert response.status_code == 415
    assert response.json()["error"]["code"] == "http_error"


def test_upload_rejects_invalid_file_signature(client: TestClient) -> None:
    token = get_access_token(client)
    response = client.post(
        "/api/v1/datasets",
        headers={"Authorization": f"Bearer {token}"},
        files={"file": ("fake.parquet", b"not parquet", "application/octet-stream")},
    )

    assert response.status_code == 415


def test_upload_converts_cp1252_semicolon_csv_with_detected_header(
    client: TestClient, tmp_path: Path
) -> None:
    token = get_access_token(client)
    response = client.post(
        "/api/v1/datasets",
        headers={"Authorization": f"Bearer {token}"},
        files={
            "file": (
                "regional-sales.csv",
                "city;total\nMünchen;12.5\n".encode("cp1252"),
                "text/csv",
            )
        },
    )

    assert response.status_code == 201, response.text
    parquet = next((tmp_path / "uploads").glob("*.parquet"))
    connection = duckdb.connect()
    rows = connection.execute(f"SELECT city, total FROM read_parquet('{parquet}')").fetchall()
    connection.close()
    assert rows == [("München", 12.5)]


def test_upload_rejects_malformed_json_during_conversion(
    client: TestClient, tmp_path: Path
) -> None:
    token = get_access_token(client)
    response = client.post(
        "/api/v1/datasets",
        headers={"Authorization": f"Bearer {token}"},
        files={"file": ("broken.json", b"{invalid json}", "application/json")},
    )

    assert response.status_code == 422
    assert list((tmp_path / "uploads").iterdir()) == []


def test_upload_enforces_size_limit_and_cleans_temporary_file(
    client: TestClient, tmp_path: Path
) -> None:
    token = get_access_token(client)
    response = client.post(
        "/api/v1/datasets",
        headers={"Authorization": f"Bearer {token}"},
        files={"file": ("large.csv", b"x" * (1024 * 1024 + 1), "text/csv")},
    )

    assert response.status_code == 413
    assert response.json()["error"]["code"] == "http_error"
    assert list((tmp_path / "uploads").iterdir()) == []
