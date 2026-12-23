import pytest

from app.data.sql_validator import validate_sql
from app.llm.examples import Example, format_examples, load_examples, similar_examples
from app.llm.strategy import Strategy
from app.llm.text_to_sql import build_messages
from benchmarks.suite import load_suite


@pytest.mark.parametrize("example", load_examples(), ids=lambda example: example.question[:40])
def test_every_example_is_valid_for_its_columns(example: Example) -> None:
    validate_sql(example.sql, example.columns)


def test_the_library_does_not_leak_the_benchmark() -> None:
    asked = {question.question.casefold() for question in load_suite().questions}
    answers = {question.sql for question in load_suite().questions}

    assert not asked & {example.question.casefold() for example in load_examples()}
    assert not answers & {example.sql for example in load_examples()}


@pytest.mark.parametrize(
    ("question", "pattern"),
    [
        ("What is the running total of sales by day?", "OVER (ORDER BY"),
        ("What percentage of all revenue comes from each region?", "SUM(SUM("),
        ("Which staff earn more than the average of their department?", "JOIN averages"),
        ("For each brand, which product has the most reviews?", "ROW_NUMBER()"),
    ],
)
def test_finds_the_matching_pattern(question: str, pattern: str) -> None:
    assert any(pattern in example.sql for example in similar_examples(question, 3))


def test_unrelated_questions_get_no_examples() -> None:
    assert similar_examples("zzz qqq", 3) == []
    assert format_examples([]) == ""


def test_examples_reach_the_prompt_only_when_asked_for() -> None:
    question = "What is the running total by day?"

    plain = build_messages("schema", question)[0].content
    helped = build_messages("schema", question, strategy=Strategy(examples=2))[0].content

    assert "Examples from other tables" not in plain
    assert helped.startswith(plain) and helped.count("```sql\n") == 2
