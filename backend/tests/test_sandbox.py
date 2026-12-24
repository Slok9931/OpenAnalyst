"""Host-side tests run the runner as a plain process. Container tests need Docker."""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import duckdb
import pytest

from app.sandbox import executor
from app.sandbox.executor import SandboxError, SandboxTimeoutError, parse_output, run_python

pytest.importorskip("pandas")
pytest.importorskip("pyarrow")
RUNNER = Path(__file__).parents[1] / "sandbox" / "runner.py"


@pytest.fixture
def parquet(tmp_path: Path) -> Path:
    path = tmp_path / "d.parquet"
    with duckdb.connect() as connection:
        connection.execute(f"COPY (SELECT range AS n FROM range(5)) TO '{path}' (FORMAT parquet)")
    return path


@pytest.fixture
def local(monkeypatch: pytest.MonkeyPatch) -> None:
    """Only for trusted test code: replaces the container with a local process."""
    monkeypatch.setattr(
        executor, "docker_command", lambda name, path: [sys.executable, str(RUNNER), str(path)]
    )


@pytest.mark.usefixtures("local")
def test_returns_tables_charts_and_text(parquet: Path) -> None:
    code = (
        "print('noise'); show_text(df.n.sum()); show_table(df.describe())\n"
        "show_chart({'series': [{'type': 'line', 'data': df.n.values}]})"
    )

    output = run_python(code, parquet)

    assert output.texts == ["10"] and output.error is None
    assert output.tables[0].columns == ["index", "n"]
    assert output.charts[0]["series"][0]["data"] == [0, 1, 2, 3, 4]


@pytest.mark.usefixtures("local")
def test_reports_an_exception(parquet: Path) -> None:
    assert run_python("1/0", parquet).error == "ZeroDivisionError: division by zero"


@pytest.mark.usefixtures("local")
def test_stops_an_endless_loop(parquet: Path) -> None:
    with pytest.raises(SandboxTimeoutError):
        run_python("while True: pass", parquet, timeout_seconds=3)


@pytest.mark.usefixtures("local")
def test_limits_output(parquet: Path) -> None:
    with pytest.raises(SandboxError, match="too much output"):
        run_python("import os\nwhile True: os.write(3, b'x' * 100000)", parquet)


@pytest.mark.parametrize(
    "chart",
    [
        '{"graphic": {}}',
        '{"title": {"link": "x"}}',
        '{"series": [{"symbol": "image://https://evil.test/a"}]}',
    ],
)
def test_refuses_charts_that_reach_outside(chart: str) -> None:
    raw = f'{{"tables": [], "charts": [{chart}], "texts": []}}'.encode()

    with pytest.raises(SandboxError):
        parse_output(raw)


def test_container_is_locked_down(parquet: Path) -> None:
    command = executor.docker_command("x", parquet)

    for flag in ("--network=none", "--read-only", "--cap-drop=ALL", "--pids-limit=64"):
        assert flag in command
    assert command[-1] == executor.IMAGE and any(c.endswith("readonly") for c in command)


def _has_image() -> bool:
    if not shutil.which("docker"):
        return False
    check = subprocess.run(
        ["docker", "image", "inspect", executor.IMAGE], check=False, capture_output=True
    )
    return check.returncode == 0


needs_docker = pytest.mark.skipif(
    not os.environ.get("REQUIRE_SANDBOX") and not _has_image(),
    reason="sandbox image is not built",
)


@needs_docker
@pytest.mark.parametrize(
    "code",
    [
        "import socket; socket.create_connection(('1.1.1.1', 53), 3)",
        "open('/opt/x', 'w')",
        "open('/data/dataset.parquet', 'ab')",
        "open('/var/run/docker.sock')",
        "x = bytearray(2 * 10**9)",
    ],
)
def test_container_blocks_escapes(parquet: Path, code: str) -> None:
    try:
        assert run_python(code, parquet).error
    except SandboxError:
        pass


@needs_docker
def test_container_runs_allowed_libraries(parquet: Path) -> None:
    code = "import scipy, sklearn, statsmodels; show_text(len(df))"

    assert run_python(code, parquet).texts == ["5"]


@needs_docker
def test_the_code_sees_nothing_but_its_data(parquet: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SECRET_KEY", "must-not-reach-the-container")
    code = """
import glob, os
status = dict(line.split(":", 1) for line in open("/proc/self/status") if ":" in line)
show_table({
    "user": [os.getuid()],
    "rights": [int(status["CapEff"], 16)],
    "can_gain_rights": [int(status["NoNewPrivs"]) == 0],
    "seccomp": [int(status["Seccomp"])],
    "programs": [len(glob.glob("/proc/[0-9]*/exe"))],
    "network": [",".join(sorted(os.listdir("/sys/class/net")))],
    "secrets": ["must-not-reach" in str(dict(os.environ))],
    "data": [",".join(os.listdir("/data"))],
})
"""
    output = run_python(code, parquet)
    assert output.error is None
    [table] = output.tables
    seen = dict(zip(table.columns, table.rows[0], strict=True))
    assert seen.pop("user") != 0
    network = set(seen.pop("network").split(","))
    # Tunnel devices that every kernel lists are down and lead nowhere.
    assert "eth0" not in network and "lo" in network
    # Docker Desktop runs without a system call filter. A Linux server has one.
    docker = subprocess.run(["docker", "info"], capture_output=True, text=True, check=True).stdout
    docker = docker.replace("Profile: unconfined", "profile=unconfined")
    assert seen == {
        "rights": 0,
        "can_gain_rights": False,
        "seccomp": 0 if "profile=unconfined" in docker else 2,
        "programs": 1,
        "secrets": False,
        "data": "dataset.parquet",
    }
