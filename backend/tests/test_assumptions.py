from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.data.assumptions import describe_assumptions
from tests.test_ask_endpoint import SQL, FakeClient, ask, fake, sign_up, upload

__all__ = ["fake"]


def column(name: str, semantic_type: str = "numeric", **extra: Any) -> dict[str, Any]:
    return {"name": name, "semantic_type": semantic_type, "null_count": 0, **extra}


PROFILE = {
    "row_count": 200,
    "columns": [
        column("Amount", null_count=10),
        column("region", "category", null_count=4),
        column("day", "datetime", min="2023-01-01", max="2024-12-31"),
        column("code", "category"),
    ],
    "checks": {"duplicate_row_count": 3},
}


def texts(sql: str, rows: int | None = None) -> list[str]:
    return [item.text for item in describe_assumptions(sql, PROFILE, rows)]


def test_lists_filters_and_dates_separately() -> None:
    found = describe_assumptions(
        "SELECT code FROM dataset WHERE region = 'north' AND day >= '2024-01-01'", PROFILE
    )

    assert [item.kind for item in found] == ["filter", "dates"]
    assert "region = 'north'" in found[0].text and "2024-01-01" in found[1].text


def test_says_that_all_dates_are_used_when_nothing_limits_them() -> None:
    assert texts("SELECT code FROM dataset") == [
        'All dates are included: "day" runs from 2023-01-01 to 2024-12-31.'
    ]


@pytest.mark.parametrize(
    ("sql", "expected"),
    [
        (
            'SELECT SUM("amount") FROM dataset',
            '"Amount" is missing in 10 of 200 rows (5.0%), which are ignored.',
        ),
        (
            "SELECT region, COUNT(*) FROM dataset GROUP BY region",
            '"region" is missing in 4 of 200 rows (2.0%), shown as one group.',
        ),
        (
            "SELECT region, COUNT(*) FROM dataset GROUP BY 1",
            '"region" is missing in 4 of 200 rows (2.0%), shown as one group.',
        ),
        ("SELECT AVG(COALESCE(amount, 0)) FROM dataset", 'A missing "Amount" counts as 0.'),
        (
            "SELECT SUM(amount) FROM dataset WHERE amount IS NOT NULL",
            'Rows without a "amount" are left out.',
        ),
        (
            "SELECT SUM(TRY_CAST(code AS DOUBLE)) FROM dataset",
            'Values of "code" that are not a valid DOUBLE are ignored.',
        ),
        ("SELECT COUNT(*) FROM dataset", "3 duplicate rows are included in the figures."),
        ("SELECT code FROM dataset LIMIT 5", "Only the first 5 rows are kept."),
        (
            "WITH t AS (SELECT * FROM dataset WHERE code = 'x') SELECT COUNT(*) FROM t",
            "Only rows where code = 'x'",
        ),
    ],
)
def test_explains_each_choice(sql: str, expected: str) -> None:
    assert expected in texts(sql)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT SUM(amount) FROM dataset WHERE amount IS NOT NULL",
        "SELECT AVG(COALESCE(amount, 0)) FROM dataset",
    ],
)
def test_does_not_contradict_itself_about_missing_values(sql: str) -> None:
    assert not any("which are ignored" in text for text in texts(sql))


def test_mentions_a_limit_only_if_it_was_reached() -> None:
    assert not any("first" in t or "cut" in t for t in texts("SELECT code FROM dataset LIMIT 5", 3))
    assert "The result is cut off at 1,000 rows." in texts(
        "SELECT code FROM dataset LIMIT 1000", 1000
    )


def test_unreadable_sql_or_a_missing_profile_is_not_an_error() -> None:
    assert describe_assumptions("SELECT FROM (", PROFILE) == []
    assert describe_assumptions("SELECT 1", None) == []


def test_assumptions_are_streamed_saved_and_returned_for_edited_sql(
    client: TestClient, fake: FakeClient
) -> None:
    headers = sign_up(client, "a@example.com")
    dataset_id = upload(client, headers)
    filtered = SQL.replace("GROUP", "WHERE \"region\" = 'north' GROUP")
    fake.replies = [f"```sql\n{filtered}\n```", "North has 15."]

    events = ask(client, headers, dataset_id)

    items = dict(events)["assumptions"]["items"]
    assert items == [{"kind": "filter", "text": "Only rows where \"region\" = 'north'"}]
    url = f"/api/v1/conversations/{events[0][1]['id']}"
    saved = client.get(url, headers=headers).json()["messages"][1]["result_metadata"]
    assert saved["assumptions"] == items
    assert "Assumptions:" in client.get(f"{url}/export?format=py", headers=headers).text
    edited = client.post(
        f"/api/v1/datasets/{dataset_id}/query", headers=headers, json={"sql": filtered}
    )
    assert edited.json()["assumptions"] == items
