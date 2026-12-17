from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import pytest
from fastapi.testclient import TestClient


def get_access_token(client: TestClient) -> str:
    response = client.post(
        "/api/v1/auth/register",
        json={"email": "upload-user@example.com", "password": "a-strong-password"},
    )
    assert response.status_code == 201
    return response.json()["access_token"]


def make_xlsx() -> bytes:
    stream = BytesIO()
    with ZipFile(stream, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", "<Types/>")
        archive.writestr("xl/workbook.xml", "<workbook/>")
    return stream.getvalue()


@pytest.mark.parametrize(
    ("filename", "content_type", "contents", "expected_format"),
    [
        ("orders.csv", "text/csv", b"order_id,total\n1,12.50\n", "csv"),
        (
            "workbook.xlsx",
            "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            make_xlsx(),
            "xlsx",
        ),
        (
            "legacy.xls",
            "application/vnd.ms-excel",
            b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1xlsdata",
            "xls",
        ),
        ("records.json", "application/json", b'[{"id":1}]', "json"),
        ("table.parquet", "application/vnd.apache.parquet", b"PAR1dataPAR1", "parquet"),
    ],
)
def test_upload_supported_formats_streams_file_and_saves_metadata(
    client: TestClient,
    tmp_path: Path,
    filename: str,
    content_type: str,
    contents: bytes,
    expected_format: str,
) -> None:
    token = get_access_token(client)

    response = client.post(
        "/api/v1/datasets",
        headers={"Authorization": f"Bearer {token}"},
        files={"file": (filename, contents, content_type)},
    )

    assert response.status_code == 201
    payload = response.json()
    assert payload["original_filename"] == filename
    assert payload["file_format"] == expected_format
    assert payload["file_size_bytes"] == len(contents)
    assert "storage_path" not in payload
    stored_files = list((tmp_path / "uploads").glob(f"*.{expected_format}"))
    assert len(stored_files) == 1
    assert stored_files[0].read_bytes() == contents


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
