from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.api.v1 import ask as ask_module
from app.core import quotas
from app.core.config import Settings, get_settings
from app.main import app
from app.sandbox.executor import SandboxOutput
from tests.test_ask_endpoint import SQL, FakeClient, ask, fake, sign_up, upload

__all__ = ["fake"]


def use(**values: Any) -> None:
    settings = Settings(_env_file=None, **values)
    app.dependency_overrides[get_settings] = lambda: settings


def test_uploads_are_limited_for_each_user(client: TestClient) -> None:
    use(uploads_per_hour=2)
    first, second = sign_up(client, "a@example.com"), sign_up(client, "b@example.com")
    upload(client, first)
    upload(client, first)
    file = {"file": ("s.csv", b"a\n1\n", "text/csv")}
    response = client.post("/api/v1/datasets", headers=first, files=file)
    assert response.status_code == 429
    assert response.json()["error"]["code"] == "quota_exceeded"
    assert "Try again in 60 minutes" in response.json()["error"]["message"]
    assert int(response.headers["retry-after"]) <= quotas.HOUR + 1
    upload(client, second)


def test_queries_share_one_limit(client: TestClient) -> None:
    use(queries_per_hour=3)
    headers = sign_up(client, "a@example.com")
    url = f"/api/v1/datasets/{upload(client, headers)}"
    calls = [
        ("query", {"sql": SQL}),
        ("tests", {"column_a": "region", "column_b": "amount"}),
        ("forecast", {"date_column": "region"}),
        ("query", {"sql": SQL}),
    ]
    codes = [client.post(f"{url}/{p}", headers=headers, json=b).status_code for p, b in calls]
    # Work that failed was still work.
    assert codes[0] == 200 and codes[-1] == 429 and 429 not in codes[:-1]
    # Looking at saved things stays possible.
    assert client.get(url, headers=headers).status_code == 200


def test_storage_is_limited(client: TestClient) -> None:
    use(storage_mb_per_user=1)
    headers = sign_up(client, "a@example.com")
    big = b"a\n" + b"1234567\n" * 131_100
    files = {"file": ("s.csv", big[: 1024 * 1024], "text/csv")}
    first = client.post("/api/v1/datasets", headers=headers, files=files)
    assert first.status_code == 201, first.text
    second = client.post("/api/v1/datasets", headers=headers, files=files)
    assert second.status_code == 409
    client.delete(f"/api/v1/datasets/{first.json()['id']}", headers=headers)
    assert client.post("/api/v1/datasets", headers=headers, files=files).status_code == 201


def test_sandbox_time_is_limited(
    client: TestClient, fake: FakeClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    use(python_analysis_enabled=True, sandbox_minutes_per_day=1)
    clock = [0.0]
    monkeypatch.setattr(quotas.time, "monotonic", lambda: clock[0])

    def slow(code: str, path: Path) -> SandboxOutput:
        clock[0] += 61
        return SandboxOutput(tables=[], charts=[], texts=["done"])

    monkeypatch.setattr(ask_module, "run_python", slow)
    headers = sign_up(client, "a@example.com")
    dataset = upload(client, headers)
    fake.route = "PYTHON"
    fake.replies = ["```python\nshow_text('x')\n```"]

    assert "done" in dict(ask(client, headers, dataset))
    error = dict(ask(client, headers, dataset))["error"]
    assert error["code"] == "quota_exceeded"
    assert "a few hours" in error["message"]


def test_a_quota_frees_up_and_zero_turns_it_off(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = [0.0]
    monkeypatch.setattr(quotas.time, "monotonic", lambda: clock[0])
    quota = quotas.Quota("tests", 60)
    quota.spend("a", 1)
    with pytest.raises(quotas.QuotaExceeded):
        quota.spend("a", 1)
    quota.spend("b", 1)
    for _ in range(5):
        quota.spend("a", 0)
    clock[0] = 61
    quota.spend("a", 1)
