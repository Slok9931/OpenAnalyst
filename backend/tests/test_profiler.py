import json
import logging
from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import duckdb
import pytest
from fastapi.testclient import TestClient

from app.core.database import get_db
from app.data import profiler
from app.data.profiler import profile_parquet, profile_parquet_safely
from app.main import app
from app.models import Dataset
from app.schemas.profile import ColumnProfile, DatasetProfile


def write_parquet(path: Path, create_sql: str) -> Path:
    connection = duckdb.connect()
    connection.execute(f"CREATE TABLE source AS {create_sql}")
    connection.execute(f"COPY source TO '{path}' (FORMAT PARQUET)")
    connection.close()
    return path


def column(profile: DatasetProfile, name: str) -> ColumnProfile:
    return next(item for item in profile.columns if item.name == name)


def test_numeric_column_statistics(tmp_path: Path) -> None:
    path = write_parquet(
        tmp_path / "numbers.parquet",
        "SELECT * FROM (VALUES (1), (2), (3), (4), (NULL::INTEGER)) AS v(value)",
    )

    profile = profile_parquet(path)

    assert profile.row_count == 5
    assert profile.column_count == 1
    value = column(profile, "value")
    assert value.dtype == "INTEGER"
    assert value.semantic_type == "numeric"
    assert value.non_null_count == 4
    assert value.null_count == 1
    assert value.null_pct == 20.0
    assert value.distinct_count == 4
    assert value.distinct_is_approximate is False
    assert value.min == 1
    assert value.max == 4
    assert value.mean == 2.5
    assert value.std == pytest.approx(1.290994)
    assert value.q25 == 1.75
    assert value.median == 2.5
    assert value.q75 == 3.25
    assert value.min_length is None


def test_string_column_top_values_samples_and_lengths(tmp_path: Path) -> None:
    path = write_parquet(
        tmp_path / "strings.parquet",
        "SELECT * FROM (VALUES ('a'), ('a'), ('b'), (NULL::VARCHAR), ('ccc')) AS v(label)",
    )

    label = column(profile_parquet(path), "label")

    assert label.dtype == "VARCHAR"
    assert label.semantic_type == "category"
    assert label.null_count == 1
    assert label.distinct_count == 3
    assert [(item.value, item.count, item.pct) for item in label.top_values] == [
        ("a", 2, 50.0),
        ("b", 1, 25.0),
        ("ccc", 1, 25.0),
    ]
    assert label.sample_values == ["a", "b", "ccc"]
    assert (label.min_length, label.max_length, label.avg_length) == (1, 3, 1.5)
    assert label.mean is None


def test_unique_column_has_no_top_values_and_all_null_column_is_handled(tmp_path: Path) -> None:
    path = write_parquet(
        tmp_path / "unique.parquet",
        "SELECT i AS item, NULL::INTEGER AS nothing FROM range(1, 6) AS r(i)",
    )

    profile = profile_parquet(path)

    assert column(profile, "item").top_values == []
    nothing = column(profile, "nothing")
    assert nothing.non_null_count == 0
    assert nothing.null_pct == 100.0
    assert nothing.distinct_count == 0
    assert nothing.min is None
    assert nothing.mean is None
    assert nothing.median is None
    assert nothing.top_values == []
    assert nothing.sample_values == []


def test_temporal_columns_report_iso_range(tmp_path: Path) -> None:
    path = write_parquet(
        tmp_path / "dates.parquet",
        "SELECT * FROM (VALUES (DATE '2025-03-01', TIMESTAMPTZ '2025-01-05 10:00:00+00'), "
        "(DATE '2025-01-15', TIMESTAMPTZ '2025-02-05 10:00:00+00')) AS v(day, seen_at)",
    )

    profile = profile_parquet(path)

    day = column(profile, "day")
    assert (day.semantic_type, day.min, day.max) == ("datetime", "2025-01-15", "2025-03-01")
    assert day.mean is None
    seen_at = column(profile, "seen_at")
    assert seen_at.semantic_type == "datetime"
    assert datetime.fromisoformat(seen_at.min).astimezone(UTC) == datetime(
        2025, 1, 5, 10, tzinfo=UTC
    )
    assert datetime.fromisoformat(seen_at.max).astimezone(UTC) == datetime(
        2025, 2, 5, 10, tzinfo=UTC
    )


def test_decimal_columns_are_numeric_floats(tmp_path: Path) -> None:
    path = write_parquet(
        tmp_path / "decimals.parquet",
        "SELECT * FROM (VALUES (12.50::DECIMAL(10,2)), (3.25), (1.00)) AS v(balance_due)",
    )

    balance = column(profile_parquet(path), "balance_due")

    assert balance.min == 1.0
    assert balance.max == 12.5
    assert balance.mean == pytest.approx(5.583333)
    assert balance.semantic_type == "currency"


def test_non_finite_floats_are_excluded_and_profile_is_json_safe(tmp_path: Path) -> None:
    path = write_parquet(
        tmp_path / "floats.parquet",
        "SELECT * FROM (VALUES (1.0::DOUBLE), ('NaN'::DOUBLE), ('Infinity'::DOUBLE), (3.0)) "
        "AS v(reading)",
    )

    profile = profile_parquet(path)

    reading = column(profile, "reading")
    assert (reading.min, reading.max, reading.mean) == (1.0, 3.0, 2.0)
    assert reading.null_count == 0
    json.dumps(profile.model_dump(mode="json"), allow_nan=False)


def test_semantic_type_inference(tmp_path: Path) -> None:
    path = write_parquet(
        tmp_path / "semantic.parquet",
        """
        SELECT
            i AS order_id,
            1 + (i % 4) AS customer_id,
            i % 2 AS is_member_flag,
            CASE WHEN i % 3 = 0 THEN 'yes' ELSE 'no' END AS subscribed,
            strftime(DATE '2025-01-01' + CAST(i AS INTEGER), '%Y-%m-%d') AS created_text,
            '$' || printf('%d', 1000 + i * 7) || '.50' AS price_text,
            i * 1.5 AS unit_price,
            i * 2.5 AS score,
            ['North', 'South', 'East'][1 + i % 3] AS region,
            'This is a long free text note describing the order in detail, number ' || i AS notes,
            'tok' || printf('%05d', i * 37) AS token,
            ['Alice Smith', 'Bob Jones'][1 + i % 2] AS full_name
        FROM range(1, 31) AS r(i)
        """,
    )

    profile = profile_parquet(path)
    types = {item.name: item.semantic_type for item in profile.columns}

    assert types == {
        "order_id": "id",
        "customer_id": "id",
        "is_member_flag": "boolean",
        "subscribed": "boolean",
        "created_text": "datetime",
        "price_text": "currency",
        "unit_price": "currency",
        "score": "numeric",
        "region": "category",
        "notes": "text",
        "token": "id",
        "full_name": "category",
    }


def test_row_index_is_an_identifier_but_consecutive_years_are_not(tmp_path: Path) -> None:
    path = write_parquet(
        tmp_path / "sequence.parquet",
        "SELECT i AS row_number, i * 10 AS spaced, 1999 + i AS year " "FROM range(1, 31) AS r(i)",
    )

    profile = profile_parquet(path)

    assert column(profile, "row_number").semantic_type == "id"
    assert column(profile, "spaced").semantic_type == "numeric"
    assert column(profile, "year").semantic_type == "numeric"

    small = write_parquet(tmp_path / "short.parquet", "SELECT i AS month FROM range(1, 13) AS r(i)")
    assert column(profile_parquet(small), "month").semantic_type == "numeric"


def test_small_tables_do_not_call_unique_strings_identifiers(tmp_path: Path) -> None:
    path = write_parquet(
        tmp_path / "small.parquet",
        "SELECT * FROM (VALUES ('N'), ('S'), ('E'), ('W')) AS v(region)",
    )

    assert column(profile_parquet(path), "region").semantic_type == "category"


def test_uuid_and_nested_columns_do_not_break_profiling(tmp_path: Path) -> None:
    path = write_parquet(
        tmp_path / "nested.parquet",
        "SELECT * FROM (VALUES (uuid(), [1, 2], {'a': 1}), (uuid(), [3], {'a': 2})) "
        "AS v(ref, numbers, details)",
    )

    profile = profile_parquet(path)

    assert column(profile, "ref").semantic_type == "id"
    numbers = column(profile, "numbers")
    assert numbers.semantic_type == "other"
    assert numbers.sample_values == ["[1, 2]", "[3]"]
    assert column(profile, "details").semantic_type == "other"
    json.dumps(profile.model_dump(mode="json"), allow_nan=False)


def test_awkward_column_names_are_quoted(tmp_path: Path) -> None:
    path = write_parquet(
        tmp_path / "names.parquet",
        'SELECT 1 AS "we ""ird"" name", 2 AS "select", 3 AS "Order ID"',
    )

    profile = profile_parquet(path)

    assert [item.name for item in profile.columns] == ['we "ird" name', "select", "Order ID"]
    assert column(profile, "Order ID").semantic_type == "id"


def test_empty_dataset_has_zero_percentages(tmp_path: Path) -> None:
    path = write_parquet(
        tmp_path / "empty.parquet",
        "SELECT 1::INTEGER AS amount, 'x'::VARCHAR AS label WHERE false",
    )

    profile = profile_parquet(path)

    assert (profile.row_count, profile.column_count) == (0, 2)
    amount = column(profile, "amount")
    assert (amount.null_pct, amount.distinct_count, amount.min) == (0.0, 0, None)
    assert column(profile, "label").semantic_type == "other"


def test_large_tables_use_approximate_distinct_counts(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(profiler, "EXACT_DISTINCT_ROW_LIMIT", 2)
    path = write_parquet(
        tmp_path / "approx.parquet",
        "SELECT i % 3 AS bucket FROM range(0, 30) AS r(i)",
    )

    bucket = column(profile_parquet(path), "bucket")

    assert bucket.distinct_is_approximate is True
    assert bucket.distinct_count == 3
    assert [item.count for item in bucket.top_values] == [10, 10, 10]


def test_long_values_are_truncated(tmp_path: Path) -> None:
    path = write_parquet(
        tmp_path / "long.parquet",
        "SELECT * FROM (VALUES (repeat('x', 500)), (repeat('x', 500))) AS v(blob_text)",
    )

    blob_text = column(profile_parquet(path), "blob_text")

    assert len(blob_text.sample_values[0] or "") == profiler.MAX_VALUE_LENGTH + 1
    assert blob_text.max_length == 500


def test_profile_parquet_safely_returns_json_dict(tmp_path: Path) -> None:
    path = write_parquet(tmp_path / "ok.parquet", "SELECT 1 AS value")

    result = profile_parquet_safely(path)

    assert result is not None
    assert result["version"] == profiler.PROFILE_VERSION
    assert result["columns"][0]["name"] == "value"


def test_profile_parquet_safely_logs_and_returns_none_on_failure(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    broken = tmp_path / "broken.parquet"
    broken.write_bytes(b"not a parquet file")

    with caplog.at_level(logging.ERROR):
        assert profile_parquet_safely(broken) is None

    assert "Dataset profiling failed" in caplog.text


def stored_profile(dataset_id: str) -> dict[str, object] | None:
    session = next(app.dependency_overrides[get_db]())
    try:
        dataset = session.get(Dataset, UUID(dataset_id))
        assert dataset is not None
        return dataset.profile
    finally:
        session.close()


def test_upload_stores_profile_on_dataset(client: TestClient) -> None:
    token = client.post(
        "/api/v1/auth/register",
        json={"email": "profile-user@example.com", "password": "a-strong-password"},
    ).json()["access_token"]
    contents = (
        b"order_date,region,quantity,unit_price\n"
        b"2025-01-05,North,2,249.99\n"
        b"2025-01-08,South,5,18.50\n"
        b"2025-01-14,North,,89.00\n"
    )

    response = client.post(
        "/api/v1/datasets",
        headers={"Authorization": f"Bearer {token}"},
        files={"file": ("sales.csv", contents, "text/csv")},
    )

    assert response.status_code == 201, response.text
    assert "profile" not in response.json()
    profile = stored_profile(response.json()["id"])
    assert profile is not None
    assert profile["row_count"] == 3
    assert profile["column_count"] == 4
    columns = {item["name"]: item for item in profile["columns"]}  # type: ignore[attr-defined]
    assert columns["order_date"]["semantic_type"] == "datetime"
    assert columns["region"]["top_values"][0] == {"value": "North", "count": 2, "pct": 66.67}
    assert columns["quantity"]["null_count"] == 1
    assert columns["quantity"]["null_pct"] == 33.33
    assert columns["unit_price"]["semantic_type"] == "currency"


def test_upload_still_succeeds_when_profiling_fails(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def explode(path: Path) -> DatasetProfile:
        raise RuntimeError("profiling is down")

    monkeypatch.setattr("app.data.profiler.profile_parquet", explode)
    token = client.post(
        "/api/v1/auth/register",
        json={"email": "fallback-user@example.com", "password": "a-strong-password"},
    ).json()["access_token"]

    response = client.post(
        "/api/v1/datasets",
        headers={"Authorization": f"Bearer {token}"},
        files={"file": ("orders.csv", b"id,total\n1,5\n2,6\n", "text/csv")},
    )

    assert response.status_code == 201, response.text
    assert stored_profile(response.json()["id"]) is None
