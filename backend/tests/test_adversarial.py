import shutil
import subprocess
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.v1 import ask as ask_module
from app.data.query_runner import QueryExecutionError, run_query
from app.data.sql_validator import SQLValidationError, validate_sql
from app.sandbox.executor import SandboxError, SandboxTimeoutError, run_python
from tests.test_ask_endpoint import SQL, FakeClient, ask, fake, sign_up, upload
from tests.test_sandbox import local, needs_docker, parquet

__all__ = ["fake", "local", "parquet"]

COLUMNS = {"n": "BIGINT"}


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT 'HOME'.getenv() FROM dataset",
        'SELECT "read_text"(n) FROM dataset',
        "SELECT main.getenv('HOME')",
        "SELECT {'k': getenv('HOME')}",
        "SELECT list_transform([1], x -> getenv('HOME'))",
        "FROM read_csv('/etc/passwd')",
        "SELECT * FROM query('SELECT 1')",
        "SELECT * FROM query_table('duckdb_settings')",
        "SELECT * FROM (DESCRIBE '/etc/passwd')",
        "SELECT * FROM (SHOW duckdb_settings)",
        "SELECT * FROM dataset WHERE n IN (SELECT * FROM '/etc/passwd')",
        "SELECT * FROM pg_catalog.pg_tables",
        "SELECT current_setting('allowed_paths')",
    ],
)
def test_rejects_disguised_sql_attacks(sql: str) -> None:
    with pytest.raises(SQLValidationError):
        validate_sql(sql, COLUMNS)


def test_stops_a_valid_but_endless_query(parquet: Path) -> None:
    names = "abcdefghijklm"
    tables = ", ".join(f"dataset {name}" for name in names)
    total = " + ".join(f"{name}.n" for name in names)
    sql = validate_sql(f"SELECT SUM({total}) FROM {tables}", COLUMNS)

    with pytest.raises(QueryExecutionError):
        run_query(sql, parquet, timeout_seconds=0.5)


def test_python_never_runs_while_disabled(
    client: TestClient, fake: FakeClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    def forbidden(code: str, path: Path) -> None:
        raise AssertionError("Python must not run")

    monkeypatch.setattr(ask_module, "run_python", forbidden)
    headers = sign_up(client, "a@example.com")
    dataset_id = upload(client, headers)
    fake.route = "PYTHON"
    fake.replies = [f"```sql\n{SQL}\n```", "South has 30."]

    events = dict(ask(client, headers, dataset_id))

    assert "code" not in events and "done" in events


def test_missing_docker_never_falls_back_to_the_host(
    parquet: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    marker = tmp_path / "ran"
    monkeypatch.setenv("PATH", "")

    with pytest.raises(SandboxError, match="Docker is not available"):
        run_python(f"open({str(marker)!r}, 'w')", parquet)

    assert not marker.exists()


@pytest.mark.usefixtures("local")
def test_refuses_a_forged_reply(parquet: Path) -> None:
    with pytest.raises(SandboxError):
        run_python("import os\nos.write(3, b'{\"tables\": 1}')\nos._exit(0)", parquet)


@needs_docker
def test_os_system_cannot_reach_the_host(
    parquet: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    canary = tmp_path / "host-only"
    canary.write_text("secret")
    monkeypatch.setenv("OA_CANARY", "secret")
    network = "import socket; socket.create_connection(('1.1.1.1', 53), 3)"
    code = f"""
import os
show_text(os.system('touch /etc/changed') != 0)
show_text(os.system({f'python -c "{network}"'!r}) != 0)
show_text(os.getuid() != 0)
show_text('OA_CANARY' not in os.environ)
show_text(not os.path.exists({str(canary)!r}))
"""

    assert run_python(code, parquet).texts == ["True"] * 5


@needs_docker
def test_endless_loop_leaves_no_container(parquet: Path) -> None:
    with pytest.raises(SandboxTimeoutError):
        run_python("while True: pass", parquet, timeout_seconds=10)

    docker = shutil.which("docker")
    assert docker
    command = [docker, "ps", "--quiet", "--filter", "name=oa-sandbox"]
    # Docker lists a stopped container for a moment, until it is removed.
    deadline = time.monotonic() + 10
    while running := subprocess.run(command, check=True, capture_output=True).stdout.strip():
        assert time.monotonic() < deadline, running
        time.sleep(0.2)


@needs_docker
@pytest.mark.parametrize(
    "code",
    [
        "x = [bytearray(100_000_000) for _ in range(30)]",
        (
            "import os, time\nfor _ in range(500):\n    if os.fork() == 0:\n"
            "        time.sleep(5)\n        os._exit(0)"
        ),
        (
            "with open('/tmp/big', 'wb') as f:\n    for _ in range(200):\n"
            "        f.write(bytes(1_000_000))"
        ),
    ],
    ids=["memory-bomb", "fork-bomb", "disk-fill"],
)
def test_resource_bombs_are_contained(parquet: Path, code: str) -> None:
    try:
        assert run_python(code, parquet).error
    except SandboxError:
        pass
