import ast
from pathlib import Path

import duckdb
import pytest
from fastapi.testclient import TestClient

from app.data.dataset_checks import build_profile_with_checks
from app.data.pii import Masker, suggest_kind
from app.data.query_runner import QueryResult, ResultColumn
from app.llm.masking import NOTE
from tests.test_ask_endpoint import PROVIDER, FakeClient, ask, fake, sign_up

__all__ = ["fake"]

PEOPLE = (
    "Customer Name,Email,Phone,City,Notes,Amount\n"
    "Ana Silva,ana@shop.example,+1 555-123-4567,Lisbon,write to boss@corp.example,10\n"
    "Bob O'Hara,bob@shop.example,(555) 987-6543,Porto,call 555-222-3333 after 5,2000000\n"
    "Ana Silva,ana@shop.example,+1 555-123-4567,Lisbon,,30\n"
)
COLUMNS = {"name": "VARCHAR", "city": "VARCHAR", "amount": "INTEGER", "phone": "BIGINT"}
SECRETS = ("Silva", "O'Hara", "@shop.example", "@corp.example", "123-4567", "987-6543", "222-3333")


def upload_people(client: TestClient, headers: dict[str, str], mask: bool = True) -> str:
    files = {"file": ("people.csv", PEOPLE.encode(), "text/csv")}
    dataset = client.post("/api/v1/datasets", headers=headers, files=files).json()["id"]
    if mask:
        columns = ["Customer Name", "Email", "Phone"]
        body = {"enabled": True, "columns": columns}
        saved = client.put(f"/api/v1/datasets/{dataset}/privacy", headers=headers, json=body)
        assert saved.status_code == 200, saved.text
    return str(dataset)


def sent(fake: FakeClient) -> str:
    requests = [*fake.routing, *fake.requests]
    return "\n".join(message.content for request in requests for message in request.messages)


@pytest.mark.parametrize(
    ("name", "samples", "kind"),
    [
        ("Customer Name", [], "PERSON"),
        ("firstName", [], "PERSON"),
        ("name", [], "PERSON"),
        ("E-mail", [], "EMAIL"),
        ("reach_at", ["a@b.co", "c@d.org"], "EMAIL"),
        ("mobile_no", [], "PHONE"),
        ("col7", ["+44 20 7946 0958", "555-123-4567"], "PHONE"),
        ("product_name", ["Desk"], None),
        ("Country Name", [], None),
        ("company", [], None),
        ("order_date", ["2024-01-02", "2024-01-03"], None),
        ("telemetry", [], None),
        ("amount", [1234567890, 9876543210], None),
    ],
)
def test_suggests_personal_columns(name: str, samples: list[object], kind: str | None) -> None:
    assert suggest_kind(name, samples) == kind


@pytest.mark.parametrize(
    "text",
    [
        "Total 1234567890 and 12,345,678.90",
        "2024-01-02 to 2024-12-31 10:20:30",
        "range 10..20, mean 15, 0.123456789",
        "id 123-45-6789012345, v1.2.3, 192.168.10.200",
        "x + 1234567890",
    ],
)
def test_numbers_and_dates_are_not_phones(text: str) -> None:
    assert Masker([], {}).text(text) == text


def test_the_profile_shows_nothing_personal(tmp_path: Path) -> None:
    path = tmp_path / "d.parquet"
    duckdb.sql(
        "COPY (SELECT * FROM (VALUES ('Ana Silva', 5551234567, 'x'), "
        "('Ana Silva', 5559876543, 'y')) AS t(name, phone, city)) "
        f"TO '{path}' (FORMAT parquet)"
    )
    profile = build_profile_with_checks(path)
    assert profile is not None

    text = str(
        Masker(
            ["name", "phone"], {"name": "VARCHAR", "phone": "BIGINT", "city": "VARCHAR"}, profile
        ).profile(profile)
    )

    assert "Silva" not in text and "555" not in text
    assert "PERSON_1" in text and "'x'" in text


def test_results_hide_text_under_any_alias_and_can_be_restored() -> None:
    masker = Masker(["name"], COLUMNS)
    result = QueryResult(
        columns=[ResultColumn(name="who", dtype="VARCHAR"), ResultColumn(name="n", dtype="INT")],
        rows=[["Ana Silva", 3], ["Bob O'Hara", 4], ["Cy Day", 5]],
    )
    hidden = masker.result(result, "SELECT upper(name) AS who, 3 AS n FROM dataset", 2)
    assert hidden.rows == [["VALUE_1", 3], ["VALUE_2", 4], [None, None]]
    label = str(hidden.rows[1][0])
    assert masker.restore(f"{label} leads") == "Bob O'Hara leads"
    assert masker.restore_sql(f"name = '{label.lower()}'") == "name = 'Bob O''Hara'"
    assert ast.literal_eval(masker.restore_code(f"'{label}'")) == "Bob O'Hara"

    # A query that reads no hidden column is left alone, unless it shows a value seen before.
    fresh = Masker(["name"], COLUMNS)
    plain = fresh.result(result, "SELECT city AS who, COUNT(*) AS n FROM dataset GROUP BY 1", 3)
    assert plain.rows == [["Ana Silva", 3], ["Bob O'Hara", 4], ["Cy Day", 5]]
    assert fresh.result(result, "SELECT * FROM dataset", 1).rows[0][0] != "Ana Silva"


def test_large_numbers_are_hidden_only_with_a_numeric_column() -> None:
    result = QueryResult(columns=[ResultColumn(name="n", dtype="BIGINT")], rows=[[5551234567]])
    masker = Masker(["name", "phone"], COLUMNS)
    by_name = "SELECT SUM(amount) AS n FROM dataset GROUP BY name"
    assert masker.result(result, by_name, 1).rows == [[5551234567]]
    assert masker.result(result, "SELECT MAX(phone) AS n FROM dataset", 1).rows == [["VALUE_1"]]


def test_errors_do_not_quote_values() -> None:
    masker = Masker(["name"], COLUMNS)
    message = "Could not convert string 'Ana Silva' to INT32 when casting from column \"name\""
    hidden = masker.error(message, 'SELECT CAST("name" AS INT) FROM dataset')
    assert "Ana" not in hidden and '"name"' in hidden and "INT32" in hidden


def test_nothing_personal_is_sent_and_the_answer_is_restored(
    client: TestClient, fake: FakeClient
) -> None:
    headers = sign_up(client, "a@example.com")
    dataset = upload_people(client, headers)
    failing = 'SELECT CAST("Customer Name" AS INTEGER) FROM dataset'
    query = 'SELECT "Customer Name" AS who, SUM("Amount") AS total, max("Notes") AS note FROM '
    query += "dataset WHERE \"Customer Name\" = 'PERSON_1' GROUP BY 1"
    fake.replies = [failing, query, "PERSON_1 spent 40.\n\nNext:\n- What else did PERSON_1 buy?"]

    events = ask(client, headers, dataset, question="How much did ana silva spend?")

    by_name = dict(events)
    assert "= 'Ana Silva'" in by_name["sql"]["sql"]
    assert by_name["result"]["rows"][0][:2] == ["Ana Silva", 40]
    assert by_name["answer"] == {
        "text": "Ana Silva spent 40.",
        "from_model": True,
        "follow_ups": ["What else did Ana Silva buy?"],
    }
    assert len(fake.requests) == 3
    for secret in (*SECRETS, "ana silva"):
        assert secret not in sent(fake)
    assert "Question: How much did PERSON_" in sent(fake) and "Lisbon" in sent(fake)
    assert NOTE in fake.requests[0].messages[0].content

    # The follow-up repeats earlier questions and queries.
    query = query.replace("= 'PERSON_1'", "LIKE '%PERSON_3%'")
    fake.replies = [query, "PERSON_3 spent 2 million."]
    conversation = events[0][1]["id"]
    events = ask(client, headers, dataset, conversation, question="And does O'Hara spend more?")
    assert dict(events)["sql"]["sql"].count("LIKE '%O''Hara%'") == 1
    assert dict(events)["answer"]["text"] == "O'Hara spent 2 million."
    for secret in (*SECRETS, "ana silva"):
        assert secret not in sent(fake)
    saved = client.get(f"/api/v1/conversations/{conversation}", headers=headers).json()
    assert saved["messages"][0]["content"] == "How much did ana silva spend?"


def test_figures_about_the_result_do_not_name_people(client: TestClient, fake: FakeClient) -> None:
    headers = sign_up(client, "a@example.com")
    dataset = upload_people(client, headers)
    query = 'SELECT "Customer Name" AS who, SUM("Amount") AS total FROM dataset GROUP BY 1'
    fake.replies = [query, "Done."]

    ask(client, headers, dataset, question="Who spent most?")

    prompt = fake.requests[-1].messages[1].content
    assert "Highest total: " in prompt and "(PERSON_" in prompt
    for secret in SECRETS:
        assert secret not in sent(fake)


def test_masking_is_off_unless_chosen(client: TestClient, fake: FakeClient) -> None:
    headers = sign_up(client, "a@example.com")
    dataset = upload_people(client, headers, mask=False)
    fake.replies = ['SELECT "City" FROM dataset LIMIT 1', "Lisbon."]
    ask(client, headers, dataset)
    assert "Ana Silva" in sent(fake) and NOTE not in sent(fake)


def test_comparison_masks_too(client: TestClient, fake: FakeClient) -> None:
    headers = sign_up(client, "a@example.com")
    dataset = upload_people(client, headers)
    fake.replies = ['SELECT "Customer Name" FROM dataset'] * 2
    response = client.post(
        f"/api/v1/datasets/{dataset}/compare",
        headers=headers,
        json={"question": "Who is Ana?", "providers": [PROVIDER, PROVIDER]},
    )
    assert "Ana Silva" in response.text
    for secret in (*SECRETS, "Ana"):
        assert secret not in sent(fake)


def test_privacy_settings(client: TestClient) -> None:
    headers, other = sign_up(client, "a@example.com"), sign_up(client, "b@example.com")
    dataset = upload_people(client, headers, mask=False)
    url = f"/api/v1/datasets/{dataset}/privacy"

    before = client.get(url, headers=headers).json()
    assert before["enabled"] is False
    suggested = {c["name"]: c["suggested"] for c in before["columns"] if c["masked"]}
    assert suggested == {"Customer Name": "PERSON", "Email": "EMAIL", "Phone": "PHONE"}

    after = client.put(url, headers=headers, json={"enabled": True, "columns": ["City"]}).json()
    assert [c["name"] for c in after["columns"] if c["masked"]] == ["City"]
    assert client.get(f"/api/v1/datasets/{dataset}", headers=headers).json()["masks_personal_data"]

    assert client.put(url, headers=headers, json={"enabled": False}).json()["enabled"] is False
    bad = client.put(url, headers=headers, json={"enabled": True, "columns": ["nope"]})
    assert bad.status_code == 422
    assert client.get(url, headers=other).status_code == 404
