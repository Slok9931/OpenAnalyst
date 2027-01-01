"""Questions over several datasets."""

from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.data.assumptions import describe_assumptions
from app.data.duckdb_store import convert_to_parquet
from app.data.query_runner import QueryExecutionError, read_column_types, run_query
from app.data.sql_validator import DestructiveSQLError, SQLValidationError, validate_sql
from app.data.tables import OtherTable, find_links, join_text, name_tables
from app.llm.text_to_sql import SYSTEM_PROMPT, for_several_tables
from tests.test_ask_endpoint import FakeClient, ask, fake, sign_up
from tests.test_dashboards import create, pin

__all__ = ["fake"]

ORDERS = "order_id,customer_id,amount\n1,C1,10\n2,C1,20\n3,C2,5\n4,C9,100\n"
CUSTOMERS = "id,city\nC1,Lyon\nC2,Porto\nC3,Graz\n"
JOIN = (
    "SELECT c.city, SUM(o.amount) AS total FROM dataset AS o "
    "JOIN customers AS c ON o.customer_id = c.id GROUP BY c.city ORDER BY total DESC"
)


def add(client: TestClient, headers: dict[str, str], name: str, text: str) -> str:
    files = {"file": (name, text, "text/csv")}
    response = client.post("/api/v1/datasets", headers=headers, files=files)
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


def stored(folder: Path, name: str, text: str) -> OtherTable:
    source = folder / f"{name}.csv"
    source.write_text(text)
    path = convert_to_parquet(source, "csv", folder / f"{name}.parquet").path
    return OtherTable(uuid4(), name, path, read_column_types(path), None)


def test_names_are_short_safe_and_different() -> None:
    names = name_tables(["Customers (2025).csv", "2024 sales.xlsx", "Order", "ordér", "dataset"])

    assert names == ["customers_2025", "t_2024_sales", "order_2", "ord_r", "dataset_2"]
    assert name_tables(["a.csv", "A.tsv", "", "x" * 90]) == ["a", "a_2", "table_2", "x" * 40]
    assert name_tables(["events.jsonl", "Logs.NDJSON", "events.ndjson"]) == [
        "events",
        "logs",
        "events_2",
    ]


def test_finds_the_key_under_another_name_and_says_what_repeats(tmp_path: Path) -> None:
    orders = stored(tmp_path, "orders", ORDERS)
    customers = stored(tmp_path, "customers", CUSTOMERS)

    links = find_links(("dataset", orders.path, orders.columns), {"customers": customers})

    assert [(link.left_column, link.right_column) for link in links] == [("customer_id", "id")]
    assert links[0].right_unique and not links[0].left_unique
    assert "one customers row for each value" in join_text(
        "orders", {"customers": customers}, links
    )


def test_numbers_that_happen_to_overlap_are_not_a_key(tmp_path: Path) -> None:
    scores = stored(tmp_path, "scores", "points,stars\n1,1\n2,2\n3,3\n4,4\n5,5\n6,6\n")
    rooms = stored(tmp_path, "rooms", "floor,beds\n1,1\n2,2\n3,3\n4,4\n5,5\n6,6\n")

    links = find_links(("dataset", scores.path, scores.columns), {"rooms": rooms})

    assert links == []
    assert "no shared values" in join_text("scores", {"rooms": rooms}, links)


def test_only_the_given_tables_can_be_read(tmp_path: Path) -> None:
    orders, customers = stored(tmp_path, "o", ORDERS), stored(tmp_path, "c", CUSTOMERS)
    secret = stored(tmp_path, "secret", "a\n1\n")
    others = {"customers": customers.columns}

    safe = validate_sql(JOIN, orders.columns, others=others)
    result = run_query(safe, orders.path, others={"customers": customers.path})
    assert result.rows == [["Lyon", 30], ["Porto", 5]]

    for sql, error in [
        (JOIN.replace("customers", "users"), SQLValidationError),
        (f"SELECT * FROM read_parquet('{secret.path}')", SQLValidationError),
        ("SELECT * FROM main.customers", SQLValidationError),
        ("DELETE FROM customers", DestructiveSQLError),
        ("SELECT c.nope FROM dataset AS o JOIN customers AS c ON true", SQLValidationError),
    ]:
        with pytest.raises(error):
            validate_sql(sql, orders.columns, others=others)
    with pytest.raises(SQLValidationError):
        validate_sql(JOIN, orders.columns)
    # Even SQL that skipped the checks cannot open a file that was not given.
    with pytest.raises(QueryExecutionError):
        run_query(
            f"SELECT * FROM read_parquet('{secret.path}')",
            orders.path,
            others={"customers": customers.path},
        )


def test_a_column_with_two_types_is_not_judged_by_the_wrong_one(tmp_path: Path) -> None:
    left = stored(tmp_path, "l", "code,n\n1,1\n2,2\n")
    right = stored(tmp_path, "r", "code,m\nA,1\nB,2\n")

    sql = "SELECT COUNT(*) FROM dataset AS l, r WHERE r.code = 'A' AND l.code = 1"
    assert validate_sql(sql, left.columns, others={"r": right.columns})


def test_says_that_a_join_leaves_rows_out() -> None:
    texts = [item.text for item in describe_assumptions(JOIN, None)]
    kept = [item.text for item in describe_assumptions(JOIN.replace("JOIN", "LEFT JOIN"), None)]

    assert 'Only rows that "dataset" and "customers" have in common count.' in texts
    assert not any("in common" in text for text in kept)


def test_the_prompt_for_one_table_is_unchanged_and_the_other_allows_joins() -> None:
    several = for_several_tables(SYSTEM_PROMPT)

    assert 'Query only the table "dataset"' in SYSTEM_PROMPT and "Joins" not in SYSTEM_PROMPT
    assert "one table" not in several and 'only the table "dataset"' not in several
    assert "several related tables" in several and "alias" in several


def test_a_joined_answer_can_be_rerun_pinned_refreshed_and_exported(
    client: TestClient, fake: FakeClient
) -> None:
    headers = sign_up(client, "a@example.com")
    orders = add(client, headers, "orders.csv", ORDERS)
    customers = add(client, headers, "Customers.csv", CUSTOMERS)
    fake.replies = [f"```sql\n{JOIN}\n```", "Lyon leads."]

    events = ask(client, headers, orders, question="Total amount per city?", also=[customers])

    found = dict(events)
    tables = {"customers": customers}
    assert found["sql"]["tables"] == tables
    assert found["result"]["rows"] == [["Lyon", 30], ["Porto", 5]]
    prompt = fake.requests[0].messages[-1].content
    assert 'dataset."customer_id" = customers."id"' in prompt and "Table: customers" in prompt
    assert "several related tables" in fake.routing[0].messages[0].content

    url = f"/api/v1/datasets/{orders}/query"
    again = client.post(url, headers=headers, json={"sql": JOIN, "tables": tables})
    assert again.json()["result"]["rows"] == [["Lyon", 30], ["Porto", 5]]
    assert client.post(url, headers=headers, json={"sql": JOIN}).status_code == 422

    board = create(client, headers)
    pinned = pin(client, headers, board, orders, sql=JOIN, tables=tables)
    assert pinned.status_code == 201, pinned.text
    refreshed = client.post(f"{board}/refresh", headers=headers).json()
    assert refreshed["items"][0]["error"] is None

    conversation = found["conversation"]["id"]
    script = client.get(f"/api/v1/conversations/{conversation}/export?format=py", headers=headers)
    assert "create_view('customers')" in script.text and "Customers" in script.text

    # Without the other file the chart keeps its last result and says why.
    client.delete(f"/api/v1/datasets/{customers}", headers=headers)
    item = client.post(f"{board}/refresh", headers=headers).json()["items"][0]
    assert "customers" in item["error"] and item["result"]["rows"] == [["Lyon", 30], ["Porto", 5]]


def test_a_follow_up_without_the_other_table_does_not_see_its_query(
    client: TestClient, fake: FakeClient
) -> None:
    headers = sign_up(client, "a@example.com")
    orders = add(client, headers, "orders.csv", ORDERS)
    customers = add(client, headers, "customers.csv", CUSTOMERS)
    plain = "```sql\nSELECT SUM(amount) FROM dataset\n```"
    fake.replies = [f"```sql\n{JOIN}\n```", "Lyon.", plain, "135.", plain, "135."]
    first = ask(client, headers, orders, also=[customers])
    conversation = first[0][1]["id"]

    ask(client, headers, orders, conversation, question="And the total?", also=[customers])
    ask(client, headers, orders, conversation, question="And overall?")

    def history(number: int) -> str:
        return " ".join(m.content for m in fake.requests[number].messages[1:])

    assert "JOIN customers" in history(2)
    assert "JOIN customers" not in history(4)


def test_nobody_can_join_a_dataset_they_do_not_own(client: TestClient, fake: FakeClient) -> None:
    owner, other = sign_up(client, "a@example.com"), sign_up(client, "b@example.com")
    theirs = add(client, owner, "customers.csv", CUSTOMERS)
    mine = add(client, other, "orders.csv", ORDERS)
    tables = {"customers": theirs}

    from tests.test_ask_endpoint import PROVIDER

    body = {"question": "Total per city?", "provider": PROVIDER, "also": [theirs]}
    asked = client.post(f"/api/v1/datasets/{mine}/ask", headers=other, json=body)
    query = client.post(
        f"/api/v1/datasets/{mine}/query", headers=other, json={"sql": JOIN, "tables": tables}
    )
    pinned = pin(client, other, create(client, other), mine, sql=JOIN, tables=tables)

    assert [asked.status_code, query.status_code, pinned.status_code] == [404, 404, 404]
    assert not fake.requests and not fake.routing


def test_limits_and_names_are_checked(client: TestClient) -> None:
    headers = sign_up(client, "a@example.com")
    mine = add(client, headers, "orders.csv", ORDERS)
    url = f"/api/v1/datasets/{mine}/query"

    for tables in (
        {"dataset": mine},
        {'x" AS SELECT 1 --': mine},
        {f"t{number}": mine for number in range(4)},
    ):
        body = {"sql": "SELECT 1", "tables": tables}
        assert client.post(url, headers=headers, json=body).status_code == 422


def test_hidden_personal_data_is_not_combined(client: TestClient, fake: FakeClient) -> None:
    headers = sign_up(client, "a@example.com")
    orders = add(client, headers, "orders.csv", ORDERS)
    people = add(client, headers, "people.csv", "id,email\nC1,ann@example.com\nC2,bo@example.com\n")
    hidden = client.put(
        f"/api/v1/datasets/{people}/privacy",
        headers=headers,
        json={"enabled": True, "columns": ["email"]},
    )
    assert hidden.status_code < 300, hidden.text

    from tests.test_ask_endpoint import PROVIDER

    body = {"question": "Total per email?", "provider": PROVIDER, "also": [people]}
    asked = client.post(f"/api/v1/datasets/{orders}/ask", headers=headers, json=body)

    assert asked.status_code == 422 and "personal data" in asked.text
    assert not fake.requests
