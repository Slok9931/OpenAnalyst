import json
import logging
from pathlib import Path
from uuid import UUID

import duckdb
import pytest
from fastapi.testclient import TestClient

from app.core.database import get_db
from app.data import dataset_checks
from app.data.dataset_checks import build_profile_with_checks, run_dataset_checks
from app.data.profiler import profile_parquet
from app.main import app
from app.models import Dataset
from app.schemas.dataset_checks import DatasetChecks


def write_parquet(path: Path, create_sql: str) -> Path:
    connection = duckdb.connect()
    connection.execute(f"CREATE TABLE source AS {create_sql}")
    connection.execute(f"COPY source TO '{path}' (FORMAT PARQUET)")
    connection.close()
    return path


def checks_for(path: Path) -> DatasetChecks:
    return run_dataset_checks(path, profile_parquet(path))


def test_duplicate_rows_are_counted_as_extra_copies(tmp_path: Path) -> None:
    path = write_parquet(
        tmp_path / "dupes.parquet",
        "SELECT * FROM (VALUES (1, 'a'), (1, 'a'), (2, 'b'), (1, 'a')) AS v(id, label)",
    )

    checks = checks_for(path)

    assert checks.row_count == 4
    assert checks.column_count == 2
    assert checks.duplicate_row_count == 2
    assert checks.duplicate_row_pct == 50.0


def test_duplicate_rows_treat_nulls_as_equal(tmp_path: Path) -> None:
    path = write_parquet(
        tmp_path / "null_dupes.parquet",
        "SELECT * FROM (VALUES (NULL::INTEGER, 'a'), (NULL, 'a'), (1, 'a')) AS v(id, label)",
    )

    assert checks_for(path).duplicate_row_count == 1


def test_unique_and_empty_datasets_have_no_duplicates(tmp_path: Path) -> None:
    unique = write_parquet(tmp_path / "unique.parquet", "SELECT i AS id FROM range(1, 6) AS r(i)")
    empty = write_parquet(tmp_path / "empty.parquet", "SELECT 1 AS id WHERE false")

    assert checks_for(unique).duplicate_row_count == 0
    empty_checks = checks_for(empty)
    assert (empty_checks.row_count, empty_checks.duplicate_row_count) == (0, 0)
    assert empty_checks.duplicate_row_pct == 0.0
    assert empty_checks.empty_columns == []
    assert empty_checks.constant_columns == []


def test_empty_and_constant_columns(tmp_path: Path) -> None:
    path = write_parquet(
        tmp_path / "constant.parquet",
        "SELECT 'x' AS flag, 7 AS seven, i AS n, NULL::INTEGER AS gap FROM range(5) AS r(i)",
    )

    checks = checks_for(path)

    assert checks.empty_columns == ["gap"]
    assert [(item.name, item.value) for item in checks.constant_columns] == [
        ("flag", "x"),
        ("seven", 7),
    ]


def test_single_row_dataset_has_no_constant_columns(tmp_path: Path) -> None:
    path = write_parquet(tmp_path / "one.parquet", "SELECT 'x' AS flag, 1 AS n")

    assert checks_for(path).constant_columns == []


def test_high_cardinality_columns(tmp_path: Path) -> None:
    path = write_parquet(
        tmp_path / "cardinality.parquet",
        "SELECT 'city' || (i % 60) AS city, 'group' || (i % 50) AS grouping, i % 7 AS bucket "
        "FROM range(0, 240) AS r(i)",
    )

    checks = checks_for(path)

    assert [
        (item.name, item.distinct_count, item.distinct_pct)
        for item in checks.high_cardinality_columns
    ] == [("city", 60, 25.0)]


def test_unique_identifier_strings_are_not_high_cardinality(tmp_path: Path) -> None:
    path = write_parquet(
        tmp_path / "tokens.parquet",
        "SELECT 'tok' || printf('%05d', i) AS token FROM range(0, 200) AS r(i)",
    )

    assert checks_for(path).high_cardinality_columns == []


def test_outliers_use_iqr_fences(tmp_path: Path) -> None:
    path = write_parquet(
        tmp_path / "outliers.parquet",
        "SELECT i::DOUBLE AS reading FROM range(1, 21) AS r(i) "
        "UNION ALL SELECT 1000.0 UNION ALL SELECT -500.0",
    )
    profile = profile_parquet(path)
    reading = profile.columns[0]
    assert reading.q25 is not None and reading.q75 is not None
    spread = reading.q75 - reading.q25

    checks = run_dataset_checks(path, profile)

    assert len(checks.outlier_columns) == 1
    outlier = checks.outlier_columns[0]
    assert outlier.name == "reading"
    assert (outlier.low_count, outlier.high_count, outlier.outlier_count) == (1, 1, 2)
    assert outlier.outlier_pct == 9.09
    assert outlier.lower_fence == pytest.approx(reading.q25 - 1.5 * spread)
    assert outlier.upper_fence == pytest.approx(reading.q75 + 1.5 * spread)


def test_outlier_check_skips_ids_constants_and_small_samples(tmp_path: Path) -> None:
    path = write_parquet(
        tmp_path / "skipped.parquet",
        """
        SELECT
            CASE WHEN i = 20 THEN 100000 ELSE i END AS order_id,
            CASE WHEN i = 20 THEN 100 ELSE 5 END AS flat,
            i::DOUBLE AS clean
        FROM range(1, 21) AS r(i)
        """,
    )
    tiny = write_parquet(
        tmp_path / "tiny.parquet",
        "SELECT * FROM (VALUES (1), (2), (3), (4), (900)) AS v(reading)",
    )

    assert checks_for(path).outlier_columns == []
    assert checks_for(tiny).outlier_columns == []


def test_outlier_check_ignores_non_finite_floats(tmp_path: Path) -> None:
    path = write_parquet(
        tmp_path / "nonfinite.parquet",
        "SELECT i::DOUBLE AS reading FROM range(1, 21) AS r(i) "
        "UNION ALL SELECT 'Infinity'::DOUBLE UNION ALL SELECT 'NaN'::DOUBLE",
    )

    checks = checks_for(path)

    assert checks.outlier_columns == []


def test_mixed_type_column_with_stray_text(tmp_path: Path) -> None:
    path = write_parquet(
        tmp_path / "mixed.parquet",
        "SELECT CASE WHEN i = 7 THEN 'N/A' ELSE CAST(i AS VARCHAR) END AS quantity "
        "FROM range(1, 31) AS r(i)",
    )

    checks = checks_for(path)

    assert len(checks.mixed_type_columns) == 1
    mixed = checks.mixed_type_columns[0]
    assert mixed.name == "quantity"
    assert (mixed.numeric_count, mixed.non_numeric_count) == (29, 1)
    assert mixed.numeric_pct == 96.67
    assert mixed.examples == ["N/A"]


def test_mixed_type_column_with_mostly_text_reports_numeric_examples(tmp_path: Path) -> None:
    path = write_parquet(
        tmp_path / "mostly_text.parquet",
        "SELECT CASE WHEN i % 10 < 3 THEN CAST(i AS VARCHAR) ELSE 'item' || i END AS code "
        "FROM range(1, 41) AS r(i)",
    )

    mixed = checks_for(path).mixed_type_columns[0]

    assert mixed.numeric_pct == 30.0
    assert mixed.examples == ["1", "2", "10", "11", "12"]


def test_rare_exceptions_never_round_to_zero_or_one_hundred_percent(tmp_path: Path) -> None:
    path = write_parquet(
        tmp_path / "rare.parquet",
        "SELECT CASE WHEN i = 5 THEN 'N/A' ELSE CAST(i AS VARCHAR) END AS quantity, "
        "CASE WHEN i = 5 THEN 1000000.0 ELSE (i % 100)::DOUBLE END AS reading "
        "FROM range(1, 200001) AS r(i)",
    )

    checks = checks_for(path)

    assert checks.mixed_type_columns[0].numeric_pct == 99.99
    assert checks.outlier_columns[0].outlier_count == 1
    assert checks.outlier_columns[0].outlier_pct == 0.01


def test_columns_that_are_not_mixed_are_not_reported(tmp_path: Path) -> None:
    path = write_parquet(
        tmp_path / "not_mixed.parquet",
        """
        SELECT
            ['a', 'b', 'c'][1 + i % 3] AS letters,
            CAST(i AS VARCHAR) AS all_numeric,
            CASE WHEN i = 1 THEN '42' ELSE 'name' || i END AS rare_number,
            CASE WHEN i % 2 = 0 THEN 'yes' ELSE 'no' END AS answer,
            strftime(DATE '2025-01-01' + CAST(i AS INTEGER), '%Y-%m-%d') AS created,
            CASE WHEN i % 2 = 0 THEN 'nan' ELSE 'inf' END AS special
        FROM range(1, 101) AS r(i)
        """,
    )

    assert checks_for(path).mixed_type_columns == []


def test_checks_are_json_safe(tmp_path: Path) -> None:
    path = write_parquet(
        tmp_path / "json.parquet",
        "SELECT i::DOUBLE AS reading, 'x' AS flag, CAST(i AS VARCHAR) AS text_number "
        "FROM range(1, 21) AS r(i) UNION ALL SELECT 'NaN'::DOUBLE, 'x', 'N/A'",
    )

    checks = checks_for(path)

    json.dumps(checks.model_dump(mode="json"), allow_nan=False)


def test_one_failing_check_does_not_discard_the_others(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    path = write_parquet(
        tmp_path / "isolated.parquet",
        "SELECT 'x' AS flag, i AS n FROM range(5) AS r(i)",
    )

    def explode(*args: object, **kwargs: object) -> tuple[int, float]:
        raise RuntimeError("duplicate check is down")

    monkeypatch.setattr(dataset_checks, "_duplicate_rows", explode)

    with caplog.at_level(logging.ERROR):
        checks = checks_for(path)

    assert checks.duplicate_row_count is None
    assert checks.duplicate_row_pct is None
    assert [item.name for item in checks.constant_columns] == ["flag"]
    assert "Dataset check failed: duplicate rows" in caplog.text


def test_build_profile_with_checks_adds_checks_key(tmp_path: Path) -> None:
    path = write_parquet(tmp_path / "ok.parquet", "SELECT 1 AS value UNION ALL SELECT 1")

    result = build_profile_with_checks(path)

    assert result is not None
    assert result["columns"][0]["name"] == "value"
    assert result["checks"]["version"] == dataset_checks.CHECKS_VERSION
    assert result["checks"]["duplicate_row_count"] == 1


def test_build_profile_with_checks_returns_profile_when_checks_fail(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = write_parquet(tmp_path / "ok.parquet", "SELECT 1 AS value")

    def explode(*args: object, **kwargs: object) -> DatasetChecks:
        raise RuntimeError("checks are down")

    monkeypatch.setattr(dataset_checks, "run_dataset_checks", explode)

    result = build_profile_with_checks(path)

    assert result is not None
    assert result["row_count"] == 1
    assert "checks" not in result


def test_build_profile_with_checks_returns_none_when_profiling_fails(tmp_path: Path) -> None:
    broken = tmp_path / "broken.parquet"
    broken.write_bytes(b"not a parquet file")

    assert build_profile_with_checks(broken) is None


def stored_profile(dataset_id: str) -> dict[str, object] | None:
    session = next(app.dependency_overrides[get_db]())
    try:
        dataset = session.get(Dataset, UUID(dataset_id))
        assert dataset is not None
        return dataset.profile
    finally:
        session.close()


def test_upload_stores_dataset_checks(client: TestClient) -> None:
    token = client.post(
        "/api/v1/auth/register",
        json={"email": "checks-user@example.com", "password": "a-strong-password"},
    ).json()["access_token"]
    lines = ["id,amount,quantity"]
    lines += [f"{i},{i * 2},{i}" for i in range(1, 21)]
    lines += ["21,9999,N/A", "3,6,3"]
    contents = ("\n".join(lines) + "\n").encode()

    response = client.post(
        "/api/v1/datasets",
        headers={"Authorization": f"Bearer {token}"},
        files={"file": ("orders.csv", contents, "text/csv")},
    )

    assert response.status_code == 201, response.text
    profile = stored_profile(response.json()["id"])
    assert profile is not None
    checks = profile["checks"]
    assert isinstance(checks, dict)
    assert checks["row_count"] == 22
    assert checks["duplicate_row_count"] == 1
    assert [item["name"] for item in checks["outlier_columns"]] == ["amount"]
    assert checks["outlier_columns"][0]["high_count"] == 1
    assert [item["name"] for item in checks["mixed_type_columns"]] == ["quantity"]
    assert checks["mixed_type_columns"][0]["examples"] == ["N/A"]
