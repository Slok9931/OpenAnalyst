"""What people see when the data or the model lets them down: a reason, and whatever is known."""

from collections.abc import Iterator
from pathlib import Path

import duckdb
import pytest
from fastapi.testclient import TestClient

from app.data import query_runner
from app.data.query_runner import QueryMemoryError, QueryResult, ResultColumn, run_query
from app.data.sql_validator import SQLValidationError, plain_message, validate_sql
from app.llm import LLMServiceError
from app.llm.errors import LLMQuotaExceededError
from app.llm.explanation import build_messages, summarize
from app.llm.litellm_client import _translate_error
from tests.test_ask_endpoint import SQL, FakeClient, ask, fake, sign_up, upload

__all__ = ["fake"]


@pytest.fixture
def headers(client: TestClient) -> Iterator[dict[str, str]]:
    yield sign_up(client, "states@example.com")


@pytest.mark.parametrize(
    ("content", "reason"),
    [
        (b"\n\n\n", "CSV file is empty"),
        (b"a,b\n1,2\n3,4,5,6\n", "CSV row 3 has more fields than the detected columns"),
    ],
)
def test_an_unreadable_csv_says_what_is_wrong(
    client: TestClient, headers: dict[str, str], content: bytes, reason: str
) -> None:
    files = {"file": ("x.csv", content, "text/csv")}
    response = client.post("/api/v1/datasets", headers=headers, files=files)
    assert response.status_code == 422
    assert response.json()["error"]["message"] == reason
    assert client.get("/api/v1/datasets", headers=headers).json()["items"] == []


@pytest.mark.parametrize("path", ["profile", "insights", "cleaning", "preview"])
def test_a_dataset_without_rows_still_opens(
    client: TestClient, headers: dict[str, str], path: str
) -> None:
    files = {"file": ("x.csv", b"a,b\n", "text/csv")}
    created = client.post("/api/v1/datasets", headers=headers, files=files).json()
    assert created["row_count"] == 0
    response = client.get(f"/api/v1/datasets/{created['id']}/{path}", headers=headers)
    assert response.status_code == 200


def test_the_result_is_kept_when_the_model_fails_afterwards(
    client: TestClient, headers: dict[str, str], fake: FakeClient
) -> None:
    dataset_id = upload(client, headers)
    fake.replies = [f"```sql\n{SQL}\n```", LLMServiceError()]
    events = dict(ask(client, headers, dataset_id))

    assert "error" not in events
    assert "Try again shortly" in events["warning"]["message"]
    assert events["answer"]["from_model"] is False
    assert "30 (south)" in events["answer"]["text"]

    saved = client.get(f"/api/v1/conversations/{events['conversation']['id']}", headers=headers)
    assert '"rows":[["south",30],["north",15]]' in saved.text.replace(" ", "")


def test_an_edited_query_gets_a_short_reason(client: TestClient, headers: dict[str, str]) -> None:
    dataset_id = upload(client, headers)
    body = {"sql": "SELECT SUM(region) FROM dataset"}
    response = client.post(f"/api/v1/datasets/{dataset_id}/query", headers=headers, json=body)
    assert response.status_code == 422
    message = response.json()["error"]["message"]
    assert message.startswith('Column "region" is text')
    assert "\n" not in message


def test_database_errors_lose_their_noise_but_keep_the_point() -> None:
    with pytest.raises(SQLValidationError) as caught:
        validate_sql("SELECT nope FROM dataset", {"amount": "BIGINT"})
    text = plain_message(caught.value)
    assert "nope" in text
    assert "LINE 1" not in text and "Binder Error" not in text


def _rows(count: int) -> QueryResult:
    columns = [ResultColumn(name="city", dtype="VARCHAR"), ResultColumn(name="n", dtype="BIGINT")]
    return QueryResult(columns=columns, rows=[[f"c{i}", i] for i in range(count)])


def test_a_cut_off_result_is_never_called_complete() -> None:
    full, cut = _rows(999), _rows(1000)
    facts = ["Highest n: 9"]
    assert "cut off" not in build_messages(full, "q", "SELECT", facts)[1].content
    prompt = build_messages(cut, "q", "SELECT", facts)[1].content
    assert "cut off at 1000 rows" in prompt
    assert "about all" not in prompt
    assert "there may be more" in summarize(cut, "SELECT city, n FROM dataset").text


def test_a_result_with_very_long_texts_is_stopped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "x.parquet"
    duckdb.sql("SELECT repeat('x', 1000) AS t, i FROM range(500) r(i)").write_parquet(str(path))
    assert len(run_query("SELECT * FROM dataset", path).rows) == 500
    monkeypatch.setattr(query_runner, "MAX_RESULT_CHARS", 200_000)
    with pytest.raises(QueryMemoryError, match="fewer columns or rows"):
        run_query("SELECT * FROM dataset", path)
    assert len(run_query("SELECT i FROM dataset", path).rows) == 500


def test_payment_required_means_out_of_credits_whatever_the_text() -> None:
    class PaymentError(Exception):
        status_code = 402

    assert isinstance(_translate_error(PaymentError("Top up"), []), LLMQuotaExceededError)
