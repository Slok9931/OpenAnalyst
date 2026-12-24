from pathlib import Path
from typing import Any

import duckdb
import pandas as pd
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.data.cleaning import CleaningError, apply_steps, suggest_steps
from app.data.dataset_checks import build_profile_with_checks
from app.schemas.cleaning import CleaningStep, CleaningSuggestion
from tests.test_ask_endpoint import sign_up


def step(operation: str, column: str | None = "x", **extra: Any) -> CleaningStep:
    return CleaningStep.model_validate({"operation": operation, "column": column, **extra})


def clean(tmp_path: Path, values: list[Any], *steps: CleaningStep) -> tuple[list[Any], list[int]]:
    source, target = tmp_path / "in.parquet", tmp_path / "out.parquet"
    pd.DataFrame({"x": values, "n": range(len(values))}).to_parquet(source)
    affected = apply_steps(source, steps, target)
    rows = duckdb.sql(f"SELECT x FROM read_parquet('{target}')").fetchall()
    return [row[0] for row in rows], affected


@pytest.mark.parametrize(
    ("values", "applied", "expected", "affected"),
    [
        ([" a", "b ", "", None], step("trim_text"), ["a", "b", None, None], 3),
        (["N/A", "-", "a-b"], step("placeholders_to_missing"), [None, None, "a-b"], 2),
        (["North", "north", "North"], step("merge_spellings"), ["North"] * 3, 1),
        (["$1,200.50", "45%", "-3", "1,50", "abc", "$"], step("convert_to_number"), [1200.5, 45.0, -3.0, None, None, None], 3),
        ([1, None, 3, 8], step("drop_missing"), [1, 3, 8], 1),
        ([1.0, None, 3.0, 8.0], step("fill_missing", method="median"), [1, 3, 3, 8], 1),
        (["a", None, "a", "b"], step("fill_missing", method="mode"), ["a", "a", "a", "b"], 1),
        (["a", None], step("fill_missing", method="value", value="it's"), ["a", "it's"], 1),
    ],
)  # fmt: skip
def test_each_step_changes_only_what_it_says(
    tmp_path: Path, values: list[Any], applied: CleaningStep, expected: list[Any], affected: int
) -> None:
    assert clean(tmp_path, values, applied) == (expected, [affected])


def test_dates_are_read_in_the_chosen_order(tmp_path: Path) -> None:
    values = ["03/04/2024", "25/12/2024", "bad"]

    found, affected = clean(tmp_path, values, step("convert_to_date", date_format="%d/%m/%Y"))

    assert [str(day) for day in found] == ["2024-04-03", "2024-12-25", "None"] and affected == [2]


def test_duplicates_keep_the_first_row_and_the_order(tmp_path: Path) -> None:
    source, target = tmp_path / "in.parquet", tmp_path / "out.parquet"
    pd.DataFrame({"a": [3, 1, 3, 2, 1], "b": list("xyxzy")}).to_parquet(source)

    affected = apply_steps(source, [step("drop_duplicates", None)], target)

    rows = duckdb.sql(f"SELECT a FROM read_parquet('{target}')").fetchall()
    assert affected == [2] and rows == [(3,), (1,), (2,)]


@pytest.mark.parametrize(
    ("values", "bad"),
    [
        ([1, 2], step("trim_text")),
        (["a"], step("fill_missing", method="mean")),
        ([1, None], step("fill_missing", method="value", value="abc")),
        ([1], step("drop_missing", 'no" such')),
    ],
)
def test_a_step_that_does_not_fit_is_refused(
    tmp_path: Path, values: list[Any], bad: CleaningStep
) -> None:
    with pytest.raises(CleaningError):
        clean(tmp_path, values, bad)


@pytest.mark.parametrize(
    "options",
    [
        {"operation": "drop_missing"},
        {"operation": "drop_duplicates", "column": "x"},
        {"operation": "fill_missing", "column": "x"},
        {"operation": "fill_missing", "column": "x", "method": "value"},
        {"operation": "convert_to_date", "column": "x", "date_format": "'; DROP TABLE data"},
    ],
)
def test_incomplete_steps_are_invalid(options: dict[str, Any]) -> None:
    with pytest.raises(ValidationError):
        CleaningStep.model_validate(options)


def suggestions(tmp_path: Path, data: dict[str, list[Any]]) -> dict[str, CleaningSuggestion]:
    path = tmp_path / "data.parquet"
    pd.DataFrame(data).to_parquet(path)
    profile = build_profile_with_checks(path)
    assert profile is not None
    return {item.title: item for item in suggest_steps(path, profile)}


def test_suggests_a_fix_for_every_planted_problem(tmp_path: Path) -> None:
    found = suggestions(
        tmp_path,
        {
            "city": ["Paris", "paris", " Rome", "Rome", "n/a", "Rome"] * 5,
            "price": ["$1,000", "$20", "$30.5", "$4", "$5", "$6"] * 5,
            "day": [f"{n}/12/2024" for n in range(1, 31)],
            "zip": ["01234", "01235", "10000"] * 10,
            "age": [None, 20.0, 30.0] * 10,
            "empty": [None] * 30,
        },
    )

    assert {
        'Remove extra spaces from "city"',
        'Treat "n/a", "-" and similar in "city" as missing',
        'Give values in "city" that differ only in case one spelling',
        'Turn "price" into numbers',
        'Turn "day" into dates, read as day/month/year',
        'Remove the column "empty"',
        'Fill missing values in "age" with the median',
        'Remove rows without a "age"',
    } == set(found)
    assert not found['Fill missing values in "age" with the median'].recommended


def test_dates_that_could_be_read_two_ways_are_left_to_the_user(tmp_path: Path) -> None:
    found = suggestions(tmp_path, {"day": ["01/02/2024", "03/04/2024"] * 5, "n": range(10)})

    readings = [item for title, item in found.items() if "dates" in title]
    assert len(readings) == 2 and not any(item.recommended for item in readings)
    assert "pick one" in readings[0].detail


MESSY = b"city,amount,note\nParis,10,\n paris,,\nRome,30,\nRome,30,\n"


def test_steps_are_applied_logged_and_undone_one_by_one(client: TestClient, tmp_path: Path) -> None:
    headers = sign_up(client, "a@example.com")
    files = {"file": ("m.csv", MESSY, "text/csv")}
    dataset_id = client.post("/api/v1/datasets", headers=headers, files=files).json()["id"]
    url = f"/api/v1/datasets/{dataset_id}"
    before = client.get(f"{url}/preview", headers=headers).json()["rows"]
    steps = [
        {"operation": "fill_missing", "column": "amount", "method": "value", "value": "7"},
        {"operation": "drop_duplicates"},
        {"operation": "drop_column", "column": "note"},
    ]

    applied = client.post(f"{url}/cleaning", headers=headers, json={"steps": steps}).json()

    assert (applied["row_count"], applied["column_count"]) == (3, 2)
    assert [entry["affected"] for entry in applied["log"]] == [4, 1, 1]
    rows = client.get(f"{url}/preview", headers=headers).json()["rows"]
    assert [row["amount"] for row in rows] == [10, 7, 30]
    profile = client.get(f"{url}/profile", headers=headers).json()
    assert profile["row_count"] == 3 and len(profile["columns"]) == 2

    # Undo the middle step only.
    entry = applied["log"][1]["id"]
    undone = client.delete(f"{url}/cleaning/{entry}", headers=headers).json()
    assert undone["row_count"] == 4 and len(undone["log"]) == 2
    assert client.delete(f"{url}/cleaning/{entry}", headers=headers).status_code == 404

    restored = client.delete(f"{url}/cleaning", headers=headers).json()
    assert restored["log"] == []
    assert client.get(f"{url}/preview", headers=headers).json()["rows"] == before
    assert len(list((tmp_path / "uploads").iterdir())) == 1


def test_a_failed_step_changes_nothing_and_deleting_removes_every_file(
    client: TestClient, tmp_path: Path
) -> None:
    headers = sign_up(client, "a@example.com")
    files = {"file": ("m.csv", MESSY, "text/csv")}
    dataset_id = client.post("/api/v1/datasets", headers=headers, files=files).json()["id"]
    url = f"/api/v1/datasets/{dataset_id}"
    good = {"operation": "drop_duplicates"}
    bad = {"operation": "drop_missing", "column": "nope"}

    failed = client.post(f"{url}/cleaning", headers=headers, json={"steps": [good, bad]})

    assert failed.status_code == 422 and "nope" in failed.json()["error"]["message"]
    assert client.get(url, headers=headers).json()["row_count"] == 4
    assert client.get(f"{url}/cleaning", headers=headers).json()["log"] == []

    client.post(f"{url}/cleaning", headers=headers, json={"steps": [good]})
    assert len(list((tmp_path / "uploads").iterdir())) == 2
    other = sign_up(client, "b@example.com")
    for method, path in (("GET", ""), ("DELETE", "")):
        assert client.request(method, f"{url}/cleaning{path}", headers=other).status_code == 404
    assert client.delete(url, headers=headers).status_code == 204
    assert list((tmp_path / "uploads").iterdir()) == []
