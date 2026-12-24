import os
import subprocess
import sys
from pathlib import Path

import pytest
from sqlalchemy import create_engine, func, select
from sqlalchemy.orm import Session

from app.data.dataset_checks import build_profile_with_checks
from app.data.duckdb_store import convert_to_parquet
from app.data.facts import describe_result
from app.data.query_runner import read_column_types, run_query
from app.data.schema_summary import build_schema_text
from app.data.sql_validator import validate_sql
from app.llm.explanation import build_messages, split_reply, unsupported_numbers
from app.models import Conversation, Dashboard, Dataset, Message, User
from demo.content import DATASETS, QUESTIONS, write_datasets
from demo.model import MODELS, explain, write_sql

BACKEND = Path(__file__).parent.parent


@pytest.fixture(scope="module")
def tables(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Path]:
    folder = tmp_path_factory.mktemp("demo")
    stored = {}
    for path in write_datasets(folder):
        stored[path.stem] = folder / f"{path.stem}.parquet"
        convert_to_parquet(path, "csv", stored[path.stem])
    return stored


@pytest.mark.parametrize("model", MODELS)
def test_prepared_queries_return_rows(tables: dict[str, Path], model: str) -> None:
    for question in QUESTIONS.values():
        path = tables[question.dataset]
        sql = write_sql(f"Question: {question.text}", model)
        safe = validate_sql(sql, read_column_types(path), table_name="dataset")
        assert run_query(safe, path, table_name="dataset").rows, question.text


def test_demo_answers_pass_the_number_check(tables: dict[str, Path]) -> None:
    for question in QUESTIONS.values():
        result = run_query(question.sql, tables[question.dataset], table_name="dataset")
        facts = describe_result(result, question.sql)
        prompt = build_messages(result, question.text, question.sql, facts)[1].content
        text, follow_ups = split_reply(explain(prompt))

        assert "**" in text and question.text not in follow_ups
        assert unsupported_numbers(text, result, question.text, question.sql, facts) == []


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("Total quantity by region", '"region", ROUND(SUM("quantity")'),
        ("Average unit price by category", 'ROUND(AVG("unit_price")'),
        ("How did quantity change by month?", "DATE_TRUNC('month', \"order_date\")"),
        ("Which rows have a missing discount?", '"discount" IS NULL'),
        ("Tell me something", "COUNT(*)"),
    ],
)
def test_other_questions_get_a_simple_query(
    tables: dict[str, Path], question: str, expected: str
) -> None:
    path = tables["store_orders"]
    schema = build_schema_text(
        build_profile_with_checks(path), table_name="dataset", question=question
    )
    sql = write_sql(f"<schema>\n{schema}\n</schema>\n\nQuestion: {question}", MODELS[0])

    assert expected in sql
    assert run_query(
        validate_sql(sql, read_column_types(path), table_name="dataset"), path, table_name="dataset"
    ).rows


def seed(tmp_path: Path, url: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "DATABASE_URL": url, "UPLOAD_STORAGE_DIR": str(tmp_path / "uploads")}
    env["KEY_STORAGE_MODE"] = "browser"
    if url.startswith("sqlite"):
        migrate = [sys.executable, "-m", "alembic", "upgrade", "head"]
        subprocess.run(migrate, cwd=BACKEND, env=env, check=True, capture_output=True)
    return subprocess.run(
        [sys.executable, "-m", "demo.seed"],
        cwd=BACKEND,
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )


def test_seeding_twice_replaces_the_demo_content(tmp_path: Path) -> None:
    url = f"sqlite:///{tmp_path / 'demo.db'}"
    for _ in range(2):
        result = seed(tmp_path, url)
        assert result.returncode == 0, result.stderr + result.stdout

    with Session(create_engine(url)) as db:
        assert db.scalars(select(User.email)).all() == ["demo@example.com"]
        newest = select(Dataset.name).order_by(Dataset.created_at.desc())
        assert db.scalars(newest).all() == DATASETS[::-1]
        assert db.scalar(select(func.count(Conversation.id))) == 6
        assert db.scalar(select(func.count(Dashboard.id))) == 3
        assert db.scalar(select(func.count(Message.id))) == 2 * len(QUESTIONS)
    assert len(list((tmp_path / "uploads").glob("*.parquet"))) == len(DATASETS)


def test_seeding_refuses_a_shared_database(tmp_path: Path) -> None:
    result = seed(tmp_path, "postgresql://nobody@127.0.0.1:1/none")

    assert result.returncode != 0
    assert "only for a local SQLite database" in result.stderr
