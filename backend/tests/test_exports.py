import json
import os
import subprocess
import sys
from pathlib import Path
from xml.etree import ElementTree

import nbformat
import pytest
from fastapi.testclient import TestClient

from app.data.query_runner import QueryResult, ResultColumn
from app.data.visualization import visualize
from app.exports.charts import chart_svg
from app.exports.files import attachment
from app.exports.notebook import build_cells, to_notebook, to_script
from app.exports.steps import Step
from tests.test_ask_endpoint import SQL, FakeClient, ask, fake, sign_up, upload

__all__ = ["fake"]

REPLY = f"```sql\n{SQL}\n```"


def result(columns: dict[str, str], rows: list[list[object]]) -> QueryResult:
    names = [ResultColumn(name=name, dtype=dtype) for name, dtype in columns.items()]
    return QueryResult(columns=names, rows=rows)


@pytest.mark.parametrize(
    ("columns", "rows", "expected"),
    [
        ({"region": "VARCHAR", "n": "BIGINT"}, [["a<b>&", 3], ["b", -2], [None, None]], "a&lt;b"),
        (
            {"month": "DATE", "n": "DOUBLE"},
            [["2024-01-01", 1.5], ["2024-02-01", None], ["2024-03-01", 2.0]],
            "2024-03-01",
        ),
        ({"year": "INTEGER", "n": "BIGINT"}, [[2020, 5], [2021, 5]], "2021"),
        ({"x": "DOUBLE", "y": "DOUBLE"}, [[1.0, 2.0], [3.0, 4.0]], "<circle"),
        ({"region": "VARCHAR", "n": "BIGINT"}, [["a", 0], ["b", 0]], "<rect"),
    ],
)
def test_draws_every_chart_the_app_builds(
    columns: dict[str, str], rows: list[list[object]], expected: str
) -> None:
    option = visualize(result(columns, rows)).option

    svg = chart_svg(option, 'A "chart" \x00')

    assert svg is not None and expected in svg
    ElementTree.fromstring(svg)


@pytest.mark.parametrize(
    "option",
    [
        None,
        {},
        {"series": "x"},
        {"series": [{"type": "pie", "data": []}]},
        {"series": [{"type": "line", "data": []}], "xAxis": {"type": "time"}},
    ],
)
def test_leaves_out_charts_it_cannot_draw(option: dict[str, object] | None) -> None:
    assert chart_svg(option) is None


def sample_steps() -> list[Step]:
    shown = result({"region": "VARCHAR", "total": "BIGINT"}, [["south", 30], ["north", 15]])
    return [
        Step(
            question="Total by region?\nimport os",
            answer="South has 30.",
            sql=SQL,
            columns=["region", "total"],
            rows=shown.rows,
            row_count=2,
            chart=visualize(shown).model_dump(),
        ),
        Step(question="And profit?", answer="The model gave up", failed=True, sql="SELECT nope"),
        Step(
            question="Average?",
            answer="The mean is 15.",
            code='show_text(f"The mean is {df.amount.mean():.0f}.")\nshow_table(df.head(1))',
            python={
                "texts": ["The mean is 15."],
                "tables": [{"columns": ["a"], "rows": [[1]]}],
                "charts": [],
            },
        ),
    ]


def test_the_notebook_is_valid_and_holds_results_and_charts() -> None:
    cells = build_cells("My analysis", "sales.parquet", sample_steps())

    notebook = nbformat.reads(to_notebook(cells), as_version=4)

    nbformat.validate(notebook)
    outputs = [output for cell in notebook.cells for output in cell.get("outputs", [])]
    kinds = {kind for output in outputs for kind in output.get("data", {})}
    assert {"text/html", "image/svg+xml"} <= kinds
    assert not any("SELECT nope" in cell.source for cell in notebook.cells)


def test_the_script_runs_and_gives_the_same_numbers(tmp_path: Path) -> None:
    import pandas as pd

    data = pd.DataFrame({"region": ["north", "south", "north"], "amount": [10, 30, 5]})
    data.to_parquet(tmp_path / "it's sales.parquet")
    script = to_script(build_cells("My analysis", "it's sales.parquet", sample_steps()))
    (tmp_path / "analysis.py").write_text(script, encoding="utf-8")

    done = subprocess.run(
        [sys.executable, "analysis.py"],
        cwd=tmp_path,
        env={**os.environ, "MPLBACKEND": "Agg", "MPLCONFIGDIR": str(tmp_path)},
        capture_output=True,
        text=True,
        check=False,
    )

    assert done.returncode == 0, done.stderr
    assert "south" in done.stdout and "30" in done.stdout
    assert "The mean is 15." in done.stdout


@pytest.mark.parametrize("sql", ['SELECT "a"', "SELECT '\\d'", 'SELECT """x"""', "SELECT 1"])
def test_any_sql_survives_as_a_python_string(sql: str) -> None:
    cells = build_cells("t", "d.parquet", [Step(question="q", answer="a", sql=sql)])
    seen: list[str] = []

    class Connection:
        def sql(self, text: str) -> "Connection":
            seen.append(text.strip())
            return self

        def df(self) -> None:
            return None

    source = next(cell.source for cell in cells if cell.source.startswith("answer_1 ="))
    exec(source, {"connection": Connection(), "display": lambda _: None})  # noqa: S102

    assert seen == [sql]


def test_file_names_are_safe() -> None:
    header = attachment('../a"b\r\nX: 1 ☃', "py")["Content-Disposition"]

    assert "\r" not in header and "\n" not in header and "/" not in header
    assert header.startswith('attachment; filename="')
    assert header.isascii()


def test_exports_a_conversation_and_its_data(client: TestClient, fake: FakeClient) -> None:
    owner = sign_up(client, "a@example.com")
    dataset_id = upload(client, owner)
    fake.replies = [REPLY, "South has 30."]
    conversation_id = ask(client, owner, dataset_id)[0][1]["id"]
    url = f"/api/v1/conversations/{conversation_id}/export"

    notebook = client.get(url, headers=owner)
    script = client.get(url, headers=owner, params={"format": "py"})
    data = client.get(f"/api/v1/datasets/{dataset_id}/download", headers=owner)

    assert notebook.headers["content-disposition"].count("Total by region") == 1
    assert "All dates" not in notebook.text and "Assumptions" not in notebook.text
    assert "South has 30." in json.dumps(json.loads(notebook.text))
    assert "DATA_PATH = 's.parquet'" in script.text and "SUM(" in script.text
    assert data.content.startswith(b"PAR1") and "s.parquet" in data.headers["content-disposition"]
    assert client.get(url, headers=owner, params={"format": "exe"}).status_code == 422

    other = sign_up(client, "b@example.com")
    assert client.get(url, headers=other).status_code == 404
    download = client.get(f"/api/v1/datasets/{dataset_id}/download", headers=other)
    assert download.status_code == 404
