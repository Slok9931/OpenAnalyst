import time
from io import BytesIO
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.v1.datasets import get_max_upload_bytes, get_upload_storage_dir
from app.core.config import get_settings
from app.core.database import get_db
from app.main import create_app
from app.models import Base


def register_user(client: TestClient, email: str) -> str:
    response = client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "a-strong-password"},
    )
    assert response.status_code == 201, response.text
    return str(response.json()["access_token"])


def upload_file(
    client: TestClient,
    token: str,
    filename: str,
    content: bytes,
    content_type: str = "application/octet-stream",
) -> dict[str, object]:
    response = client.post(
        "/api/v1/datasets",
        headers={"Authorization": f"Bearer {token}"},
        files={"file": (filename, content, content_type)},
    )
    assert response.status_code == 201, response.text
    return dict(response.json())


@pytest.mark.parametrize(
    ("encoding", "text", "expected_city"),
    [
        ("utf-8-sig", "city,total\nMünchen,12.5\n", "München"),
        ("cp1252", "city,total\nMünchen,12.5\n", "München"),
        ("cp1251", "city,total\nМосква,12.5\n", "Москва"),
        ("cp1256", "city,total\nالقاهرة,12.5\n", "القاهرة"),
        ("utf-16", "city,total\n東京,12.5\n", "東京"),
        ("utf-16-le", "city,total\nTokyo,12.5\n", "Tokyo"),
        ("utf-16-be", "city,total\nParis,12.5\n", "Paris"),
    ],
)
def test_upload_handles_diverse_and_legacy_csv_encodings(
    client: TestClient, encoding: str, text: str, expected_city: str
) -> None:
    token = register_user(client, f"enc-{encoding}@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    uploaded = upload_file(client, token, "cities.csv", text.encode(encoding), "text/csv")
    preview = client.get(f"/api/v1/datasets/{uploaded['id']}/preview", headers=headers)

    assert preview.status_code == 200
    assert preview.json()["rows"] == [{"city": expected_city, "total": 12.5}]


def test_upload_handles_corrupted_utf8_bytes_via_fallback_and_rejects_binary_garbage(
    client: TestClient,
) -> None:
    token = register_user(client, "bad-bytes@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    # Corrupted single-byte sequence (invalid in UTF-8 and undefined in cp1252) falls back safely.
    messy_csv = b"name,note\nAlice,ok\nBob,bad\x81byte\n"
    uploaded = upload_file(client, token, "corrupted.csv", messy_csv, "text/csv")
    assert uploaded["row_count"] == 2

    # Actual binary payload (PNG header with control bytes) disguised as .csv is rejected.
    fake_csv = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
    rejected = client.post(
        "/api/v1/datasets",
        headers=headers,
        files={"file": ("image.csv", fake_csv, "text/csv")},
    )
    assert rejected.status_code == 415


def test_upload_rejects_corrupted_excel_parquet_and_empty_files(client: TestClient) -> None:
    token = register_user(client, "corrupt-formats@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    for filename, payload, expected_status in (
        ("empty.csv", b"", 400),
        ("bad.xlsx", b"PK\x03\x04not-a-real-xlsx", 415),
        ("bad.xls", b"not-an-ole-file", 415),
        ("bad.parquet", b"PAR1truncated", 415),
    ):
        resp = client.post(
            "/api/v1/datasets",
            headers=headers,
            files={"file": (filename, payload, "application/octet-stream")},
        )
        assert resp.status_code == expected_status, filename


def test_xlsx_with_merged_banner_and_grouped_headers_parses_cleanly(client: TestClient) -> None:
    from openpyxl import Workbook

    wb = Workbook()
    ws = wb.active
    ws.append([None, None, None, None, None])
    ws.append(["2025 Quarterly Sales Report", None, None, None, None])
    ws.merge_cells("A2:E2")
    ws.append(["ID", "Customer", None, "Order", None])
    ws.merge_cells("A3:A4")
    ws.merge_cells("B3:C3")
    ws.merge_cells("D3:E3")
    ws.append([None, "First", "Last", "Year", "Amount"])
    ws.append([1, "Alice", "Smith", 2025, 120.5])
    ws.append([2, "Bob", "Jones", 2025, 45.0])
    stream = BytesIO()
    wb.save(stream)

    token = register_user(client, "xlsx-merged@example.com")
    headers = {"Authorization": f"Bearer {token}"}
    uploaded = upload_file(
        client,
        token,
        "merged.xlsx",
        stream.getvalue(),
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )

    assert uploaded["row_count"] == 2
    assert uploaded["column_count"] == 5

    profile = client.get(f"/api/v1/datasets/{uploaded['id']}/profile", headers=headers).json()
    assert [col["name"] for col in profile["columns"]] == [
        "ID",
        "Customer_First",
        "Customer_Last",
        "Order_Year",
        "Order_Amount",
    ]
    assert profile["columns"][4]["semantic_type"] == "currency"

    preview = client.get(f"/api/v1/datasets/{uploaded['id']}/preview", headers=headers).json()
    assert preview["rows"][0] == {
        "ID": 1,
        "Customer_First": "Alice",
        "Customer_Last": "Smith",
        "Order_Year": 2025,
        "Order_Amount": 120.5,
    }


def test_xls_with_merged_banner_and_grouped_headers_parses_cleanly(client: TestClient) -> None:
    import xlwt

    wb = xlwt.Workbook()
    ws = wb.add_sheet("Report")
    ws.write_merge(0, 0, 0, 2, "Annual Summary")
    ws.write_merge(1, 1, 0, 1, "Product")
    ws.write(1, 2, "Metrics")
    ws.write(2, 0, "Name")
    ws.write(2, 1, "Category")
    ws.write(2, 2, "Units")
    ws.write(3, 0, "Widget")
    ws.write(3, 1, "Hardware")
    ws.write(3, 2, 15)
    ws.write(4, 0, "Gadget")
    ws.write(4, 1, "Hardware")
    ws.write(4, 2, 30)
    stream = BytesIO()
    wb.save(stream)

    token = register_user(client, "xls-merged@example.com")
    headers = {"Authorization": f"Bearer {token}"}
    uploaded = upload_file(
        client, token, "merged.xls", stream.getvalue(), "application/vnd.ms-excel"
    )

    profile = client.get(f"/api/v1/datasets/{uploaded['id']}/profile", headers=headers).json()
    assert [col["name"] for col in profile["columns"]] == [
        "Product_Name",
        "Product_Category",
        "Metrics_Units",
    ]
    assert profile["row_count"] == 2


def test_empty_columns_in_csv_and_xlsx_are_preserved_and_flagged(client: TestClient) -> None:
    from openpyxl import Workbook

    token = register_user(client, "empty-cols@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    # CSV with both a named empty column and an unnamed blank column header.
    csv_bytes = b"id,empty_notes,,amount\n1,,,10.5\n2,,,20.0\n"
    csv_uploaded = upload_file(client, token, "empty_cols.csv", csv_bytes, "text/csv")
    csv_profile = client.get(
        f"/api/v1/datasets/{csv_uploaded['id']}/profile", headers=headers
    ).json()
    assert [col["name"] for col in csv_profile["columns"]] == [
        "id",
        "empty_notes",
        "column_3",
        "amount",
    ]
    assert csv_profile["checks"]["empty_columns"] == ["empty_notes", "column_3"]

    # XLSX with an empty middle column and trailing blank cell padding.
    wb = Workbook()
    ws = wb.active
    ws.append(["id", "blank_col", "score"])
    ws.append([1, None, 95, None, None])
    ws.append([2, "", 88, None])
    stream = BytesIO()
    wb.save(stream)

    xlsx_uploaded = upload_file(
        client,
        token,
        "empty_cols.xlsx",
        stream.getvalue(),
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
    xlsx_profile = client.get(
        f"/api/v1/datasets/{xlsx_uploaded['id']}/profile", headers=headers
    ).json()
    assert xlsx_profile["column_count"] == 3
    assert xlsx_profile["checks"]["empty_columns"] == ["blank_col"]


def test_all_sample_datasets_upload_and_profile_quickly(client: TestClient) -> None:
    sample_dir = Path(__file__).resolve().parents[2] / "sample_data"
    token = register_user(client, "sample-bench@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    expected_datasets = ("sales.csv", "ratings.csv", "hr.csv", "time_series.csv")
    started = time.perf_counter()
    for filename in expected_datasets:
        uploaded = upload_file(
            client, token, filename, (sample_dir / filename).read_bytes(), "text/csv"
        )
        profile = client.get(f"/api/v1/datasets/{uploaded['id']}/profile", headers=headers).json()
        assert profile["row_count"] > 0
        assert profile["column_count"] >= 3
        assert len(profile["columns"]) == profile["column_count"]
    elapsed = time.perf_counter() - started
    assert elapsed < 5.0


def test_large_100mb_plus_csv_uploads_profiles_and_previews_without_crashing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Build a >100 MB CSV (>1M rows so approximate distinct counting is also exercised).
    csv_path = tmp_path / "huge.csv"
    row_template = "1234567890,NorthAmericaRegion,ElectronicsCategory,199.95,2025-01-15T12:00:00Z\n"
    # 76 bytes per row -> 1,400,000 rows ≈ 106.4 MB
    block = row_template * 10_000
    with csv_path.open("w", encoding="utf-8") as output:
        output.write("order_id,region,category,amount,created_at\n")
        for _ in range(140):
            output.write(block)
    file_size = csv_path.stat().st_size
    assert file_size > 100 * 1024 * 1024

    monkeypatch.setenv("MAX_UPLOAD_MB", "200")
    monkeypatch.setenv("MAX_REQUEST_SIZE_MB", "200")
    get_settings.cache_clear()
    large_app = create_app()
    large_app.dependency_overrides[get_upload_storage_dir] = lambda: tmp_path / "large_uploads"
    large_app.dependency_overrides[get_max_upload_bytes] = lambda: 200 * 1024 * 1024

    # Ensure tables exist on the fresh engine from conftest? Use a dedicated in-memory engine cleanly.
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from sqlalchemy.pool import StaticPool

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    def override_db():
        session = session_factory()
        try:
            yield session
        finally:
            session.close()

    large_app.dependency_overrides[get_db] = override_db
    try:
        with TestClient(large_app) as large_client:
            token = register_user(large_client, "huge-file@example.com")
            headers = {"Authorization": f"Bearer {token}"}
            with csv_path.open("rb") as handle:
                resp = large_client.post(
                    "/api/v1/datasets",
                    headers=headers,
                    files={"file": ("huge.csv", handle, "text/csv")},
                )
            assert resp.status_code == 201, resp.text
            payload = resp.json()
            assert payload["file_size_bytes"] == file_size
            assert payload["row_count"] == 1_400_000
            assert payload["column_count"] == 5

            profile = large_client.get(
                f"/api/v1/datasets/{payload['id']}/profile", headers=headers
            ).json()
            assert profile["row_count"] == 1_400_000
            assert profile["columns"][0]["distinct_is_approximate"] is True

            preview = large_client.get(
                f"/api/v1/datasets/{payload['id']}/preview?limit=2&offset=0", headers=headers
            ).json()
            assert len(preview["rows"]) == 2
    finally:
        large_app.dependency_overrides.clear()
        Base.metadata.drop_all(engine)
        engine.dispose()
        get_settings.cache_clear()
