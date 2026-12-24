import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.v1 import analysis, cleaning
from app.data import file_cache
from app.data.file_cache import FileCache
from tests.test_ask_endpoint import sign_up


def test_computes_once_until_the_file_changes(tmp_path: Path) -> None:
    file, calls = tmp_path / "a", []
    file.write_text("x")
    cache: FileCache[int] = FileCache()

    def compute() -> int:
        calls.append(1)
        return len(calls)

    assert [cache.get(file, compute) for _ in range(3)] == [1, 1, 1]
    os.utime(file, ns=(1, 1))
    assert cache.get(file, compute) == 2


def test_a_failure_is_not_remembered(tmp_path: Path) -> None:
    file = tmp_path / "a"
    file.write_text("x")
    cache: FileCache[int] = FileCache()
    with pytest.raises(ZeroDivisionError):
        cache.get(file, lambda: 1 // 0)
    assert cache.get(file, lambda: 5) == 5


def test_only_the_newest_are_kept(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(file_cache, "MAX_FILES", 2)
    cache: FileCache[str] = FileCache()
    files = [tmp_path / name for name in "abc"]
    for file in files:
        file.write_text("x")
        cache.get(file, lambda file=file: file.name)
    assert cache.get(files[2], lambda: "again") == "c"
    assert cache.get(files[0], lambda: "again") == "again"


def test_cleaning_shows_new_suggestions_and_insights(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    counted = {"suggest_steps": 0, "find_insights": 0}
    for module, name in ((cleaning, "suggest_steps"), (analysis, "find_insights")):
        original = getattr(module, name)

        def count(*args, name=name, original=original):  # type: ignore[no-untyped-def]
            counted[name] += 1
            return original(*args)

        monkeypatch.setattr(module, name, count)
    headers = sign_up(client, "a@example.com")
    rows = "".join(f"{'ns'[n % 2]}{n % 3},{n * n % 97}\n" for n in range(200))
    file = {"file": ("s.csv", f"region,amount\n{rows}".encode(), "text/csv")}
    dataset = client.post("/api/v1/datasets", headers=headers, files=file).json()["id"]
    url = f"/api/v1/datasets/{dataset}"
    for _ in range(3):
        client.get(f"{url}/cleaning", headers=headers)
        before = client.get(f"{url}/insights", headers=headers).json()
    assert counted == {"suggest_steps": 1, "find_insights": 1}

    body = {"steps": [{"operation": "drop_column", "column": "amount"}]}
    client.post(f"{url}/cleaning", headers=headers, json=body)
    after = client.get(f"{url}/insights", headers=headers).json()
    assert counted == {"suggest_steps": 2, "find_insights": 2}
    assert "amount" in str(before) and "amount" not in str(after)
