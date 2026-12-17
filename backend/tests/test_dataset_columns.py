from pathlib import Path
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, inspect

from app.core.database import get_db
from app.data.schema_summary import build_schema_json, build_schema_text
from app.main import app
from app.models import Dataset


def register_user(client: TestClient, email: str) -> str:
    response = client.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "a-strong-password"},
    )
    assert response.status_code == 201, response.text
    return str(response.json()["access_token"])


def upload_csv(client: TestClient, token: str, filename: str = "sales.csv") -> str:
    contents = b"order_date,region,quantity,unit_price\n2025-01-05,North,2,25.0\n"
    response = client.post(
        "/api/v1/datasets",
        headers={"Authorization": f"Bearer {token}"},
        files={"file": (filename, contents, "text/csv")},
    )
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


def test_patch_and_get_column_descriptions_and_metrics(client: TestClient) -> None:
    token = register_user(client, "annotator@example.com")
    dataset_id = upload_csv(client, token)
    headers = {"Authorization": f"Bearer {token}"}

    initial = client.get(f"/api/v1/datasets/{dataset_id}/columns", headers=headers)
    assert initial.status_code == 200
    assert initial.json()["descriptions"] == {}
    assert initial.json()["metrics"] == {}
    assert [col["name"] for col in initial.json()["columns"]] == [
        "order_date",
        "region",
        "quantity",
        "unit_price",
    ]
    assert all(col["description"] is None for col in initial.json()["columns"])

    first_patch = client.patch(
        f"/api/v1/datasets/{dataset_id}/columns",
        headers=headers,
        json={
            "descriptions": {
                "region": "  Sales territory  ",
                "unit_price": "Unit price in USD",
            },
            "metrics": {
                "revenue": "SUM(quantity * unit_price)",
                "avg_order_qty": "AVG(quantity)",
            },
        },
    )
    assert first_patch.status_code == 200, first_patch.text
    payload = first_patch.json()
    assert payload["dataset_id"] == dataset_id
    assert payload["descriptions"] == {
        "region": "Sales territory",
        "unit_price": "Unit price in USD",
    }
    assert payload["metrics"] == {
        "revenue": "SUM(quantity * unit_price)",
        "avg_order_qty": "AVG(quantity)",
    }

    # Partial update: only touch quantity, remove region via empty string and avg_order_qty via null.
    second_patch = client.patch(
        f"/api/v1/datasets/{dataset_id}/columns",
        headers=headers,
        json={
            "descriptions": {
                "region": "   ",
                "quantity": "Units sold",
            },
            "metrics": {
                "avg_order_qty": None,
                "order_count": "COUNT(*)",
            },
        },
    )
    assert second_patch.status_code == 200, second_patch.text
    fetched = client.get(f"/api/v1/datasets/{dataset_id}/columns", headers=headers)
    assert fetched.status_code == 200
    assert fetched.json()["descriptions"] == {
        "unit_price": "Unit price in USD",
        "quantity": "Units sold",
    }
    assert {col["name"]: col["description"] for col in fetched.json()["columns"]} == {
        "order_date": None,
        "region": None,
        "quantity": "Units sold",
        "unit_price": "Unit price in USD",
    }
    assert fetched.json()["metrics"] == {
        "revenue": "SUM(quantity * unit_price)",
        "order_count": "COUNT(*)",
    }

    # Verify DB persistence and integration with schema summary builder.
    session = next(app.dependency_overrides[get_db]())
    try:
        dataset = session.get(Dataset, UUID(dataset_id))
        assert dataset is not None
        assert dataset.profile is not None
        assert dataset.column_descriptions == {
            "unit_price": "Unit price in USD",
            "quantity": "Units sold",
        }
        assert dataset.metrics == {
            "revenue": "SUM(quantity * unit_price)",
            "order_count": "COUNT(*)",
        }
        summary_text = build_schema_text(
            dataset.profile,
            table_name=dataset.name,
            column_descriptions=dataset.column_descriptions,
            metrics=dataset.metrics,
        )
        summary_json = build_schema_json(
            dataset.profile,
            table_name=dataset.name,
            column_descriptions=dataset.column_descriptions,
            metrics=dataset.metrics,
        )
    finally:
        session.close()

    assert "Unit price in USD" in summary_text
    assert "Units sold" in summary_text
    assert "revenue: SUM(quantity * unit_price)" in summary_text
    assert '"revenue":"SUM(quantity * unit_price)"' in summary_json


def test_patch_rejects_unknown_columns_without_mutating_existing_data(client: TestClient) -> None:
    token = register_user(client, "unknown-col@example.com")
    dataset_id = upload_csv(client, token)
    headers = {"Authorization": f"Bearer {token}"}

    client.patch(
        f"/api/v1/datasets/{dataset_id}/columns",
        headers=headers,
        json={"descriptions": {"region": "Territory"}},
    )

    bad = client.patch(
        f"/api/v1/datasets/{dataset_id}/columns",
        headers=headers,
        json={
            "descriptions": {"region": "Updated", "nonexistent": "Should fail"},
            "metrics": {"revenue": "SUM(unit_price)"},
        },
    )
    assert bad.status_code == 422
    assert "nonexistent" in bad.json()["error"]["message"]

    current = client.get(f"/api/v1/datasets/{dataset_id}/columns", headers=headers).json()
    assert current["descriptions"] == {"region": "Territory"}
    assert current["metrics"] == {}


def test_patch_validates_columns_from_parquet_when_profile_is_missing(client: TestClient) -> None:
    token = register_user(client, "no-profile@example.com")
    dataset_id = upload_csv(client, token)
    headers = {"Authorization": f"Bearer {token}"}

    session = next(app.dependency_overrides[get_db]())
    try:
        dataset = session.get(Dataset, UUID(dataset_id))
        assert dataset is not None
        dataset.profile = None
        session.commit()
    finally:
        session.close()

    good = client.patch(
        f"/api/v1/datasets/{dataset_id}/columns",
        headers=headers,
        json={"descriptions": {"unit_price": "Price per unit"}},
    )
    assert good.status_code == 200
    assert good.json()["descriptions"] == {"unit_price": "Price per unit"}
    assert [col["name"] for col in good.json()["columns"]] == [
        "order_date",
        "region",
        "quantity",
        "unit_price",
    ]
    assert good.json()["columns"][-1]["description"] == "Price per unit"

    bad = client.patch(
        f"/api/v1/datasets/{dataset_id}/columns",
        headers=headers,
        json={"descriptions": {"ghost_column": "Nope"}},
    )
    assert bad.status_code == 422


def test_patch_enforces_authentication_and_ownership(client: TestClient) -> None:
    owner_token = register_user(client, "owner@example.com")
    other_token = register_user(client, "other@example.com")
    dataset_id = upload_csv(client, owner_token)

    unauthenticated = client.patch(
        f"/api/v1/datasets/{dataset_id}/columns",
        json={"descriptions": {"region": "Territory"}},
    )
    assert unauthenticated.status_code == 401

    other_headers = {"Authorization": f"Bearer {other_token}"}
    assert (
        client.get(f"/api/v1/datasets/{dataset_id}/columns", headers=other_headers).status_code
        == 404
    )
    assert (
        client.patch(
            f"/api/v1/datasets/{dataset_id}/columns",
            headers=other_headers,
            json={"descriptions": {"region": "Stolen"}},
        ).status_code
        == 404
    )

    missing = client.patch(
        f"/api/v1/datasets/{uuid4()}/columns",
        headers={"Authorization": f"Bearer {owner_token}"},
        json={"descriptions": {"region": "Missing"}},
    )
    assert missing.status_code == 404


def test_patch_validates_payload_constraints(client: TestClient) -> None:
    token = register_user(client, "limits@example.com")
    dataset_id = upload_csv(client, token)
    headers = {"Authorization": f"Bearer {token}"}

    for body in (
        {"descriptions": {"": "Empty key"}},
        {"descriptions": {"region": "x" * 1001}},
        {"metrics": {"   ": "COUNT(*)"}},
        {"metrics": {"m" * 101: "COUNT(*)"}},
        {"metrics": {"revenue": "x" * 501}},
        {"metrics": {"rev": "SUM(a)", " rev ": "SUM(b)"}},
    ):
        response = client.patch(
            f"/api/v1/datasets/{dataset_id}/columns",
            headers=headers,
            json=body,
        )
        assert response.status_code == 422, body


def test_alembic_migration_0003_adds_and_removes_annotation_columns(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_path = tmp_path / "migrate.db"
    backend_dir = Path(__file__).resolve().parents[1]
    monkeypatch.setenv("DATABASE_URL", f"sqlite:///{db_path}")

    from app.core.config import get_settings

    get_settings.cache_clear()
    try:
        alembic_cfg = Config()
        alembic_cfg.set_main_option("script_location", str(backend_dir / "migrations"))

        command.upgrade(alembic_cfg, "head")
        engine = create_engine(f"sqlite:///{db_path}")
        try:
            columns = {col["name"] for col in inspect(engine).get_columns("datasets")}
            assert {"column_descriptions", "metrics"} <= columns
        finally:
            engine.dispose()

        command.downgrade(alembic_cfg, "0002_revoked_refresh_tokens")
        engine = create_engine(f"sqlite:///{db_path}")
        try:
            columns = {col["name"] for col in inspect(engine).get_columns("datasets")}
            assert "column_descriptions" not in columns
            assert "metrics" not in columns
        finally:
            engine.dispose()
    finally:
        get_settings.cache_clear()
