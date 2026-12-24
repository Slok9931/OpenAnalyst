import random
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
from fastapi.testclient import TestClient
from scipy import stats

from app.api.v1.analysis import query_runner
from app.data.dataset_checks import build_profile_with_checks
from app.data.stat_tests import AnalysisError, run_test
from app.schemas.analysis import TestResponse
from tests.test_ask_endpoint import sign_up, upload


def check(tmp_path: Path, data: dict[str, list[Any]], a: str, b: str) -> TestResponse:
    path = tmp_path / "data.parquet"
    pd.DataFrame(data).to_parquet(path)
    profile = build_profile_with_checks(path)
    assert profile is not None
    return run_test(query_runner(path), profile, a, b)


def noise(seed: int, count: int, mean: float = 0.0) -> list[float]:
    source = random.Random(seed)
    return [source.gauss(mean, 1.0) for _ in range(count)]


def test_two_groups_match_scipy_on_the_raw_values(tmp_path: Path) -> None:
    a, b = noise(1, 40, 10.0), noise(2, 60, 11.0)
    data = {"score": [*a, *b], "plan": ["x"] * 40 + ["y"] * 60}

    found = check(tmp_path, data, "plan", "score")

    expected = stats.ttest_ind(b, a, equal_var=False)
    assert found.test == "welch_t" and found.significant
    assert found.statistic == pytest.approx(expected.statistic)
    assert found.p_value == pytest.approx(expected.pvalue)
    assert "highest for y" in found.summary and "unlikely to be chance" in found.summary
    assert found.chart.kind == "bar"


def test_several_groups_match_scipy(tmp_path: Path) -> None:
    groups = [noise(seed, 30, 5.0) for seed in (3, 4, 5)]
    data = {
        "score": [value for group in groups for value in group],
        "team": [name for name in "abc" for _ in range(30)],
    }

    found = check(tmp_path, data, "score", "team")

    expected = stats.f_oneway(*groups)
    assert found.test == "anova"
    assert found.p_value == pytest.approx(expected.pvalue)
    assert not found.significant and "could easily be chance" in found.summary


def test_two_numbers_match_scipy(tmp_path: Path) -> None:
    a = noise(6, 50)
    b = [-2 * value + extra for value, extra in zip(a, noise(7, 50), strict=True)]

    found = check(tmp_path, {"a": a, "b": b}, "a", "b")

    expected = stats.pearsonr(a, b)
    assert found.effect_size == pytest.approx(expected.statistic)
    assert found.p_value == pytest.approx(expected.pvalue, rel=1e-6)
    assert "tends to fall" in found.summary and found.chart.kind == "scatter"
    assert any("cause" in warning for warning in found.warnings)


def test_two_categories_match_scipy(tmp_path: Path) -> None:
    data = {
        "gender": ["f"] * 50 + ["m"] * 50,
        "plan": ["pro"] * 40 + ["free"] * 10 + ["pro"] * 15 + ["free"] * 35,
    }

    found = check(tmp_path, data, "gender", "plan")

    expected = stats.chi2_contingency([[10, 40], [35, 15]], correction=False)
    assert found.test == "chi_square"
    assert found.p_value == pytest.approx(expected.pvalue)
    assert found.effect_label in {"medium", "large"}


def test_a_real_but_tiny_effect_is_flagged(tmp_path: Path) -> None:
    values = noise(8, 40_000)
    data = {
        "score": [v + (0.05 if i % 2 else 0) for i, v in enumerate(values)],
        "arm": ["b" if i % 2 else "a" for i in range(40_000)],
    }

    found = check(tmp_path, data, "score", "arm")

    assert found.significant and found.effect_label == "negligible"
    assert "tiny" in found.warnings[0]


@pytest.mark.parametrize(
    ("data", "a", "b"),
    [
        ({"x": [1.5, 2.5, 3.5], "g": ["a", "a", "a"]}, "x", "g"),
        ({"x": [1.5, 1.5, 2.5, 2.5], "g": ["a", "a", "b", "b"]}, "x", "g"),
        ({"x": [1.5, 2.5], "y": [1.5, 2.5]}, "x", "y"),
        ({"x": [1.5, 2.5, 3.5, 4.5], "y": [2.5] * 4}, "x", "y"),
        ({"x": [1.5, float("inf"), 3.5, 4.5], "g": ["a", "a", "b", "b"]}, "x", "g"),
        ({"x": [1.5, 2.5], "y": [1.5, 2.5]}, "x", "x"),
        ({"x": [1.5, 2.5], "y": [1.5, 2.5]}, "x", "nope"),
    ],
)
def test_unsuitable_columns_are_explained(
    tmp_path: Path, data: dict[str, list[Any]], a: str, b: str
) -> None:
    with pytest.raises(AnalysisError):
        check(tmp_path, data, a, b)


def test_the_endpoint_is_private_and_reports_problems(client: TestClient) -> None:
    owner = sign_up(client, "a@example.com")
    url = f"/api/v1/datasets/{upload(client, owner)}/tests"
    good = {"column_a": "region", "column_b": "amount"}

    refused = client.post(url, headers=owner, json=good)

    assert refused.status_code == 422
    assert "at least two groups" in refused.json()["error"]["message"]
    assert client.post(url, headers=sign_up(client, "b@example.com"), json=good).status_code == 404
