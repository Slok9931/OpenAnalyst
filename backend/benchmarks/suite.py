import math
import re
from collections.abc import Sequence
from enum import StrEnum
from itertools import permutations
from pathlib import Path
from typing import Any, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

BENCHMARKS_DIR = Path(__file__).resolve().parent
DATASETS_DIR = BENCHMARKS_DIR / "datasets"
QUESTIONS_PATH = BENCHMARKS_DIR / "questions.json"
SUITES = {
    "standard": QUESTIONS_PATH,
    # Messy tables, kept apart so that the standard scores stay comparable over time.
    "hard": BENCHMARKS_DIR / "questions_hard.json",
    # Questions that need a join between files.
    "tables": BENCHMARKS_DIR / "questions_tables.json",
}
FLOAT_TOLERANCE = 1e-6
MAX_EXTRA_COLUMNS = 2
_MIDNIGHT = re.compile(r"^(\d{4}-\d{2}-\d{2})[T ]00:00:00(?:\+00:00)?$")


class Difficulty(StrEnum):
    SIMPLE_FILTER = "simple_filter"
    AGGREGATION = "aggregation"
    JOIN = "join"
    TIME_SERIES = "time_series"
    WINDOW_FUNCTION = "window_function"
    AMBIGUOUS = "ambiguous"


class Question(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str
    dataset: str
    also: list[str] = []  # Further datasets, which the query reads under their own names.
    difficulty: Difficulty
    question: str = Field(min_length=1)
    sql: str | None = None
    rows: list[list[Any]] | None = None
    ordered: bool = False

    @property
    def expects_clarification(self) -> bool:
        return self.difficulty is Difficulty.AMBIGUOUS

    @model_validator(mode="after")
    def check_expectation(self) -> Self:
        if self.expects_clarification:
            if self.sql is not None or self.rows is not None:
                raise ValueError(f"{self.id}: an ambiguous question has no SQL or rows")
        elif not self.sql or not self.rows:
            raise ValueError(f"{self.id}: SQL and expected rows are required")
        return self


class Suite(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    version: int
    questions: list[Question]

    @model_validator(mode="after")
    def check_questions(self) -> Self:
        ids = [question.id for question in self.questions]
        if len(ids) != len(set(ids)):
            raise ValueError("Question ids must be unique")
        used = {name for q in self.questions for name in (q.dataset, *q.also)}
        missing = {name for name in used if not dataset_path(name).is_file()}
        if missing:
            raise ValueError(f"Unknown datasets: {', '.join(sorted(missing))}")
        return self


def dataset_path(name: str) -> Path:
    return DATASETS_DIR / f"{name}.csv"


def load_suite(path: Path = QUESTIONS_PATH) -> Suite:
    return Suite.model_validate_json(path.read_text(encoding="utf-8"))


def _same_value(expected: Any, actual: Any) -> bool:
    if isinstance(expected, bool) or isinstance(actual, bool):
        return expected is actual
    if isinstance(expected, int | float) and isinstance(actual, int | float):
        return math.isclose(expected, actual, rel_tol=FLOAT_TOLERANCE, abs_tol=FLOAT_TOLERANCE)
    if isinstance(expected, str) and isinstance(actual, str):
        actual = _MIDNIGHT.sub(r"\1", actual)
    return bool(expected == actual)


def _same_row(expected: Sequence[Any], actual: Sequence[Any]) -> bool:
    return len(expected) == len(actual) and all(map(_same_value, expected, actual))


def rows_match(
    expected: Sequence[Sequence[Any]], actual: Sequence[Sequence[Any]], *, ordered: bool
) -> bool:
    if len(expected) != len(actual):
        return False
    if ordered:
        return all(map(_same_row, expected, actual))
    remaining = list(actual)
    for row in expected:
        for index, candidate in enumerate(remaining):
            if _same_row(row, candidate):
                del remaining[index]
                break
        else:
            return False
    return True


def result_matches(
    expected: Sequence[Sequence[Any]], actual: Sequence[Sequence[Any]], *, ordered: bool
) -> bool:
    if not expected or not actual:
        return len(expected) == len(actual)
    wanted, found = len(expected[0]), len(actual[0])
    if not wanted <= found <= wanted + MAX_EXTRA_COLUMNS:
        return False
    return any(
        rows_match(expected, [[row[i] for i in chosen] for row in actual], ordered=ordered)
        for chosen in permutations(range(found), wanted)
    )
