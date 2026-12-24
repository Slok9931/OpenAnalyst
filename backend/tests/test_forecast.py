import math
import random
from datetime import date, timedelta

import pytest
from fastapi.testclient import TestClient

from app.data.forecast import forecast_series
from app.data.stat_tests import AnalysisError
from app.data.timeseries import Period, Series, next_period
from app.exports.charts import chart_svg
from tests.test_ask_endpoint import sign_up


def series(values: list[float], period: Period = "month") -> Series:
    start = date(2020, 1, 1)
    dates = [next_period(start, period, step) for step in range(len(values))]
    return Series(period, dates, values, "SELECT 1", "total sales")


def test_a_straight_line_is_continued() -> None:
    found = forecast_series(series([10.0 + 2 * n for n in range(24)]), 3)

    assert [p.value for p in found.forecast] == pytest.approx([58, 60, 62], abs=0.5)
    assert [p.date for p in found.forecast] == ["2022-01-01", "2022-02-01", "2022-03-01"]


def test_a_yearly_pattern_is_found() -> None:
    def real(month: int) -> float:
        return 100 + month + 30 * math.sin(month / 12 * 2 * math.pi)

    found = forecast_series(series([real(month) for month in range(48)]), 12)

    assert "seasonal" in found.method
    assert [p.value for p in found.forecast] == pytest.approx(
        [real(m) for m in range(48, 60)], abs=1
    )


def test_the_range_holds_about_as_often_as_promised() -> None:
    source = random.Random(1)
    inside = total = 0
    for _ in range(150):
        values = [100 + 0.5 * n + source.gauss(0, 5) for n in range(46)]
        found = forecast_series(series(values[:40]), 6)
        for point, real in zip(found.forecast, values[40:], strict=True):
            inside += point.low <= real <= point.high
            total += 1

    assert 0.7 <= inside / total <= 0.93


def test_counts_never_go_below_zero_and_the_range_widens() -> None:
    found = forecast_series(series([float(max(0, 40 - 2 * n)) for n in range(20)]), 8)

    assert all(point.low >= 0 and point.value >= 0 for point in found.forecast)
    noisy = forecast_series(series([50 + (n * 7919) % 11 for n in range(30)]), 10).forecast
    widths = [point.high - point.low for point in noisy]
    assert widths == sorted(widths)


def test_the_chart_can_be_drawn_in_a_report() -> None:
    found = forecast_series(series([float(n) for n in range(12)]), 3)

    assert "forecast" in (chart_svg(found.chart.option) or "")


def test_short_histories_are_refused_or_shortened() -> None:
    with pytest.raises(AnalysisError, match="at least 8"):
        forecast_series(series([1.0] * 5), 3)
    found = forecast_series(series([1.0] * 10), 60)
    assert len(found.forecast) == 5 and any("Shortened" in note for note in found.notes)


def test_the_endpoint_checks_columns_and_owner(client: TestClient) -> None:
    headers = sign_up(client, "a@example.com")
    days = [date(2024, 1, 1) + timedelta(days=n) for n in range(60)]
    rows = "".join(f"{day},{n},x{n}\n" for n, day in enumerate(days))
    files = {"file": ("s.csv", f"day,amount,name\n{rows}".encode(), "text/csv")}
    dataset_id = client.post("/api/v1/datasets", headers=headers, files=files).json()["id"]
    url = f"/api/v1/datasets/{dataset_id}/forecast"

    def post(**body: object) -> tuple[int, dict[str, object]]:
        response = client.post(url, headers=headers, json=body)
        return response.status_code, response.json()

    status, found = post(date_column="day", value_column="amount", horizon=5)
    assert status == 200 and found["period"] == "day" and len(found["forecast"]) == 5  # type: ignore[arg-type]
    assert post(date_column="day")[1]["label"] == "number of rows"
    assert post(date_column="name")[0] == 422
    assert post(date_column="day", value_column="name")[0] == 422
    assert post(date_column="nope")[0] == 422
    assert post(date_column="day", period="year")[0] == 422
    other = sign_up(client, "b@example.com")
    assert client.post(url, headers=other, json={"date_column": "day"}).status_code == 404
