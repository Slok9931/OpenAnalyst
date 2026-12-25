import json
import random
from collections import Counter
from functools import cache
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.data.duckdb_store import convert_to_parquet
from app.data.query_runner import read_column_types, run_query
from app.data.sql_validator import validate_sql
from benchmarks import make_hard_data
from benchmarks.fingerprint import RESULTS_PATH, prompt_fingerprint
from benchmarks.suite import (
    SUITES,
    Difficulty,
    Question,
    dataset_path,
    load_suite,
    rows_match,
)

SUITE = load_suite()
HARD = load_suite(SUITES["hard"])
TABLES = load_suite(SUITES["tables"])
ANSWERABLE = [
    question
    for suite in (SUITE, HARD, TABLES)
    for question in suite.questions
    if not question.expects_clarification
]


@pytest.fixture(scope="module")
def parquet_for(tmp_path_factory: pytest.TempPathFactory):
    directory = tmp_path_factory.mktemp("benchmarks")

    @cache
    def convert(name: str) -> Path:
        target = directory / f"{name}.parquet"
        return convert_to_parquet(dataset_path(name), "csv", target).path

    return convert


def test_suite_has_the_planned_size_and_coverage() -> None:
    assert 50 <= len(SUITE.questions) <= 100
    assert 4 <= len({question.dataset for question in SUITE.questions}) <= 5
    counts = Counter(question.difficulty for question in SUITE.questions)
    assert set(counts) == set(Difficulty)
    assert min(counts.values()) >= 5


def test_the_hard_suite_uses_other_datasets_and_covers_every_kind() -> None:
    assert not {q.dataset for q in HARD.questions} & {q.dataset for q in SUITE.questions}
    counts = Counter(question.difficulty for question in HARD.questions)
    assert set(counts) == set(Difficulty)
    assert counts[Difficulty.AMBIGUOUS] >= 10


def test_the_tables_suite_joins_files() -> None:
    assert len(TABLES.questions) >= 12 and all(question.also for question in TABLES.questions)
    assert max(len(question.also) for question in TABLES.questions) == 2


def test_the_hard_datasets_are_the_ones_the_script_writes(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(make_hard_data, "DATASETS_DIR", tmp_path)
    makers = ("clinic_visits", "fleet_trips", "plant_output", "donations")
    for number, name in enumerate(makers):
        getattr(make_hard_data, name)(random.Random(make_hard_data.SEED + number))

        assert (tmp_path / f"{name}.csv").read_bytes() == dataset_path(name).read_bytes()
    make_hard_data.club_files(random.Random(make_hard_data.SEED + 10))
    for path in tmp_path.glob("club_*.csv"):
        assert path.read_bytes() == dataset_path(path.stem).read_bytes()


def test_question_texts_are_unique_per_dataset() -> None:
    texts = [(question.dataset, question.question.casefold()) for question in SUITE.questions]
    assert len(texts) == len(set(texts))


@pytest.mark.parametrize("question", ANSWERABLE, ids=lambda question: question.id)
def test_expected_rows_match_the_reference_sql(question: Question, parquet_for) -> None:
    parquet = parquet_for(question.dataset)
    others = {name: parquet_for(name) for name in question.also}
    columns = {name: read_column_types(path) for name, path in others.items()}
    sql = validate_sql(question.sql, read_column_types(parquet), others=columns)

    result = run_query(sql, parquet, others=others)

    assert rows_match(question.rows, result.rows, ordered=question.ordered), result.rows


def test_rows_match_respects_order_only_when_asked() -> None:
    assert rows_match([["a", 1], ["b", 2]], [["b", 2], ["a", 1]], ordered=False)
    assert not rows_match([["a", 1], ["b", 2]], [["b", 2], ["a", 1]], ordered=True)


def test_rows_match_tolerates_float_noise_but_not_wrong_values() -> None:
    assert rows_match([[0.3, None]], [[0.1 + 0.2, None]], ordered=True)
    assert not rows_match([[0.3]], [[0.31]], ordered=True)
    assert not rows_match([[1], [1]], [[1], [2]], ordered=False)
    assert not rows_match([[1]], [[1, 2]], ordered=False)


def test_an_answerable_question_needs_expected_rows() -> None:
    with pytest.raises(ValidationError):
        Question(
            id="x",
            dataset="orders",
            difficulty=Difficulty.AGGREGATION,
            question="?",
            sql="SELECT 1",
        )


def test_the_prompts_are_the_ones_that_were_benchmarked() -> None:
    recorded = json.loads(RESULTS_PATH.read_text(encoding="utf-8"))

    assert recorded["prompt_fingerprint"] == prompt_fingerprint(), (
        "The prompts changed. Run the benchmark, then update benchmarks/results.json and "
        "docs/benchmarks.md. See docs/benchmarks.md for how."
    )
