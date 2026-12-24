from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.api.v1.analysis import query_runner
from app.data.dataset_checks import build_profile_with_checks
from app.data.insights import find_insights
from app.data.text_dates import read_text_dates
from app.data.timeseries import load_series
from app.schemas.insights import Insight
from tests.test_ask_endpoint import sign_up, upload


def save(tmp_path: Path, data: dict[str, list[object]]) -> Path:
    path = tmp_path / "data.parquet"
    pd.DataFrame(data).to_parquet(path)
    return path


def insights(path: Path) -> list[Insight]:
    profile = build_profile_with_checks(path)
    assert profile is not None
    return find_insights(path, profile, query_runner(path))


def test_finds_what_was_planted_in_the_data(tmp_path: Path) -> None:
    count = 730
    amount = [100.0 + day * 0.3 + (day % 7) for day in range(count)]
    amount[400] = 9000.0
    path = save(
        tmp_path,
        {
            "day": [date(2023, 1, 1) + timedelta(days=day) for day in range(count)],
            "region": ["north" if day % 10 < 7 else "south" for day in range(count)],
            "amount": amount,
            "tax": [value * 0.2 for value in amount],
            "note": [None if day % 2 else "x" for day in range(count)],
        },
    )

    found = insights(path)

    titles = {insight.title: insight for insight in found}
    kinds = [insight.kind for insight in found]
    assert set(kinds) == {"finding", "trend", "anomaly", "correlation", "quality"}
    share = next(i for i in found if i.kind == "finding")
    assert share.title.startswith("north makes up 7") and share.chart.kind == "bar"
    assert any("2024-02-01" in title for title in titles)
    assert "amount and tax strongly rise together" in titles
    assert "note is missing in 50% of rows" in titles


def test_even_and_random_data_gives_no_findings(tmp_path: Path) -> None:
    path = save(
        tmp_path,
        {
            "group": ["a", "b", "c", "d"] * 50,
            "amount": [float(10 + (row * 7919) % 13) for row in range(200)],
        },
    )

    found = insights(path)

    # What is left is a description, and it is marked as one.
    assert [insight.kind for insight in found] == ["overview", "overview"]
    assert found[1].title == "Rows are spread fairly evenly over 4 values of group"


def test_dates_in_mixed_text_formats_are_read_and_reported(tmp_path: Path) -> None:
    formats = ["%Y-%m-%d", "%m/%d/%Y", "%d-%m-%Y"]
    days = [date(2023, 1, 1) + timedelta(days=n) for n in range(360)]
    written: list[object] = [day.strftime(formats[n % 3]) for n, day in enumerate(days)]
    path = save(tmp_path, {"seen": written, "count": [1.0 + n for n in range(360)]})

    read = read_text_dates(query_runner(path), "seen")
    found = insights(path)

    assert read is not None and read.usable and read.unread == 0
    rows = query_runner(path)(
        f"SELECT MIN({read.expression}) AS a, MAX({read.expression}) AS b, "
        f"COUNT(DISTINCT {read.expression}) AS n FROM dataset"
    ).rows
    assert [[str(value) for value in row] for row in rows] == [["2023-01-01", "2023-12-26", "360"]]
    quality = next(i for i in found if i.kind == "quality")
    assert quality.title == "seen is written in 3 different ways"
    assert "120 as MM/DD/YYYY" in quality.detail and "120 as DD-MM-YYYY" in quality.detail
    assert any(i.kind == "trend" for i in found)


def test_unclear_dates_are_not_guessed(tmp_path: Path) -> None:
    path = save(tmp_path, {"seen": ["01/02/2024", "03/04/2024"] * 10})
    assert read_text_dates(query_runner(path), "seen") is None

    path = save(tmp_path, {"seen": ["2024-01-05"] * 5 + ["01/02/2024"] * 15})
    read = read_text_dates(query_runner(path), "seen")
    assert read is not None and read.unread == 15 and not read.usable


@pytest.mark.parametrize(("yes", "no"), [(True, False), (1, 0)])
def test_finds_where_something_happens_more_often(tmp_path: Path, yes: object, no: object) -> None:
    path = save(
        tmp_path,
        {
            "plan": ["free", "paid"] * 100,
            "churned": [yes if n % 2 == 0 and n % 5 < 3 else no for n in range(200)],
        },
    )

    finding = next(i for i in insights(path) if i.kind == "finding")

    assert finding.title == "churned is most common for plan free"
    assert "60% of the rows for free and in 0% for paid" in finding.detail
    assert finding.result.rows == [["free", 60.0], ["paid", 0.0]]


def test_the_furthest_of_many_groups_is_not_a_finding(tmp_path: Path) -> None:
    # 27% against 9% looks large, but among 10 groups of 45 rows it can happen by chance.
    hits = [12, 11, 10, 9, 9, 8, 8, 7, 6, 4]
    path = save(
        tmp_path,
        {
            "country": [f"c{group}" for group in range(10) for _ in range(45)],
            "churned": [n < hits[group] for group in range(10) for n in range(45)],
        },
    )

    assert {insight.kind for insight in insights(path)} == {"overview"}


def test_an_overview_describes_each_kind_of_column(tmp_path: Path) -> None:
    path = save(
        tmp_path,
        {
            "stay": [1 + n % 45 for n in range(450)],
            "back": [int(n % 5 == 0) for n in range(450)],
            "ward": [None if n % 90 == 0 else "ab"[n // 3 % 2] for n in range(450)],
        },
    )

    found = {i.title: i for i in insights(path) if i.kind == "overview"}

    spread = found["Half of the stay values are between 12 and 34"]
    assert "Each bar covers a range of 5." in spread.detail
    assert spread.chart.kind == "bar"
    assert [row[0] for row in spread.result.rows][:3] == ["0", "5", "10"]
    assert sum(row[1] for row in spread.result.rows) == 450
    assert "back is 1 in 20% of rows" in found
    ward = found["Rows are spread fairly evenly over 2 values of ward"]
    assert "5 rows have no ward." in ward.detail


@pytest.mark.parametrize(
    "data",
    [
        {"a": [1, 2, 3]},
        {'a b"c': [None] * 20, "x": ["same"] * 20},
        {"when": [None] * 19 + [date(2024, 1, 1)], "amount": [1.0] * 20},
        {"amount": [float("nan"), float("inf")] * 10, "kind": ["a", "b"] * 10},
        {"amount": [-5.0, -1.0] * 10, "kind": ["a", "b"] * 10},
    ],
)
def test_awkward_data_is_not_an_error(tmp_path: Path, data: dict[str, list[object]]) -> None:
    insights(save(tmp_path, data))


def test_an_unfinished_last_month_is_dropped_and_gaps_are_filled(tmp_path: Path) -> None:
    days = [date(2024, 1, 1) + timedelta(days=n) for n in range(400)]
    days = [day for day in days if day.month != 5]
    path = save(tmp_path, {"day": days, "n": [1.0] * len(days)})

    series = load_series(query_runner(path), "day", "n")

    assert series.period == "month"
    assert series.dates[-1] == date(2025, 1, 1)  # February 2025 has only a few days.
    assert series.values[4] == 0.0 and len(series.values) == 13
    assert len(series.notes) == 2


def test_one_row_per_month_has_no_unfinished_month(tmp_path: Path) -> None:
    months = [date(2023 + n // 12, n % 12 + 1, 1) for n in range(24)]
    path = save(tmp_path, {"month": months, "n": [1.0] * 24})

    series = load_series(query_runner(path), "month", "n")

    assert len(series.values) == 24 and series.notes == []


def test_insights_are_private(client: TestClient) -> None:
    owner = sign_up(client, "a@example.com")
    url = f"/api/v1/datasets/{upload(client, owner)}/insights"

    assert client.get(url, headers=owner).json()["insights"] == []
    assert client.get(url, headers=sign_up(client, "b@example.com")).status_code == 404
    assert client.get(url).status_code == 401
