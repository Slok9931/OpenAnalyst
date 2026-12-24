from datetime import date, timedelta
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from app.api.v1.analysis import query_runner
from app.data.dataset_checks import build_profile_with_checks
from app.data.insights import find_insights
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

    assert insights(path) == []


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
