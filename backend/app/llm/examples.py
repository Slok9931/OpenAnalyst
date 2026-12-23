"""Pick worked examples that resemble a question.

The library covers tables that are not in the benchmark, so scores show whether the examples
teach the model a pattern and not whether it has seen the answer.
"""

import math
from collections import Counter
from functools import lru_cache
from pathlib import Path

from pydantic import BaseModel, ConfigDict, TypeAdapter

from app.data.schema_summary import question_terms

LIBRARY_PATH = Path(__file__).with_name("examples.json")


class Example(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    columns: dict[str, str]
    question: str
    sql: str


@lru_cache
def load_examples() -> tuple[Example, ...]:
    text = LIBRARY_PATH.read_text(encoding="utf-8")
    return tuple(TypeAdapter(list[Example]).validate_json(text))


@lru_cache
def _weights() -> dict[str, float]:
    """Rare terms such as "rank" say more about the query than common ones such as "total"."""
    library = load_examples()
    seen = Counter(term for example in library for term in question_terms(example.question))
    return {term: math.log(1 + len(library) / count) for term, count in seen.items()}


def similar_examples(question: str, limit: int) -> list[Example]:
    """The closest examples, best first. Unrelated ones are left out."""
    terms = question_terms(question)
    weights = _weights()

    def score(example: Example) -> float:
        words = question_terms(example.question)
        shared = sum(weights[term] for term in terms & words)
        return shared / math.sqrt(sum(weights[term] ** 2 for term in words) or 1.0)

    ranked = sorted(((score(e), e) for e in load_examples()), key=lambda pair: -pair[0])
    return [example for value, example in ranked[:limit] if value > 0]


def format_examples(examples: list[Example]) -> str:
    if not examples:
        return ""
    blocks = [
        f"Columns: {', '.join(f'{name} {dtype}' for name, dtype in example.columns.items())}\n"
        f"Question: {example.question}\n```sql\n{example.sql}\n```"
        for example in examples
    ]
    return (
        "\n\nExamples from other tables. Copy the pattern, never the column names:\n\n"
        + "\n\n".join(blocks)
    )
