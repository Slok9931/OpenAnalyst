"""Run untrusted Python against one dataset in a throwaway Docker container.

There is deliberately no fallback that runs the code on the host.
"""

import contextlib
import os
import subprocess
import threading
import uuid
from pathlib import Path
from typing import Annotated, Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

IMAGE = "openanalyst-sandbox"
TIMEOUT_SECONDS = 30.0
MEMORY = "512m"
MAX_OUTPUT_BYTES = 2_000_000
MAX_CODE_CHARS = 20_000
_CHART_KEYS = frozenset(
    {"title", "legend", "grid", "tooltip", "xAxis", "yAxis", "series", "visualMap", "dataset"}
)


class SandboxError(Exception):
    """The code could not be run, or what came back cannot be used."""


class SandboxTimeoutError(SandboxError):
    pass


class SandboxTable(BaseModel):
    model_config = ConfigDict(extra="forbid")

    columns: list[str] = Field(max_length=100)
    rows: list[list[Any]] = Field(max_length=1000)


class SandboxOutput(BaseModel):
    """`error` is set when the code itself raised."""

    model_config = ConfigDict(extra="forbid")

    tables: list[SandboxTable] = Field(max_length=5)
    charts: list[dict[str, Any]] = Field(max_length=3)
    texts: list[Annotated[str, Field(max_length=5000)]] = Field(max_length=10)
    error: str | None = Field(default=None, max_length=500)


def _user() -> str:
    """Use the backend's own user, so the container can read the file it wrote."""
    if hasattr(os, "getuid") and os.getuid() != 0:
        return f"{os.getuid()}:{os.getgid()}"
    return "65534:65534"


def docker_command(name: str, parquet_path: Path) -> list[str]:
    source = str(parquet_path.resolve())
    if "," in source:
        raise SandboxError("The dataset path cannot be mounted")
    return [
        "docker",
        "run",
        "--rm",
        "--interactive",
        f"--name={name}",
        "--pull=never",
        "--network=none",
        "--ipc=none",
        "--read-only",
        "--tmpfs=/tmp:rw,noexec,nosuid,size=64m",
        f"--memory={MEMORY}",
        f"--memory-swap={MEMORY}",
        "--cpus=1",
        "--pids-limit=64",
        "--cap-drop=ALL",
        "--security-opt=no-new-privileges",
        f"--user={_user()}",
        "--log-driver=none",
        "--env=HOME=/tmp",
        "--env=OPENBLAS_NUM_THREADS=1",
        f"--mount=type=bind,source={source},target=/data/dataset.parquet,readonly",
        IMAGE,
    ]


def _check_chart(value: object) -> None:
    """Refuse addresses, which would make the viewer's browser contact another server."""
    if isinstance(value, dict):
        for key, item in value.items():
            if key in {"link", "sublink"}:
                raise SandboxError("Charts cannot contain links")
            _check_chart(item)
    elif isinstance(value, list):
        for item in value:
            _check_chart(item)
    elif isinstance(value, str) and ("//" in value or value.startswith(("image:", "data:"))):
        raise SandboxError("Charts cannot refer to external content")


def parse_output(raw: bytes) -> SandboxOutput:
    try:
        output = SandboxOutput.model_validate_json(raw)
    except ValidationError as error:
        raise SandboxError("The analysis returned unusable output") from error
    for chart in output.charts:
        if not chart.keys() <= _CHART_KEYS:
            raise SandboxError("The chart uses options that are not allowed")
        _check_chart(chart)
    return output


def run_python(
    code: str, parquet_path: Path, *, timeout_seconds: float = TIMEOUT_SECONDS
) -> SandboxOutput:
    """Blocks until the container ends, so call it from a worker thread."""
    if len(code) > MAX_CODE_CHARS:
        raise SandboxError("The code is too long")
    name = f"oa-sandbox-{uuid.uuid4().hex}"
    command = docker_command(name, parquet_path)
    try:
        process = subprocess.Popen(
            command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL
        )
    except OSError as error:
        raise SandboxError("Docker is not available") from error

    expired = threading.Event()

    def stop() -> None:
        with contextlib.suppress(OSError, subprocess.TimeoutExpired):
            subprocess.run(["docker", "kill", name], check=False, capture_output=True, timeout=10)
        process.kill()

    def expire() -> None:
        expired.set()
        stop()

    timer = threading.Timer(timeout_seconds, expire)
    timer.start()
    try:
        assert process.stdin and process.stdout
        with contextlib.suppress(OSError):
            process.stdin.write(code.encode())
            process.stdin.close()
        raw = process.stdout.read(MAX_OUTPUT_BYTES + 1)
        if len(raw) > MAX_OUTPUT_BYTES:
            stop()
            raise SandboxError("The analysis produced too much output")
        status = process.wait()
    finally:
        timer.cancel()
        if process.poll() is None:
            stop()
        process.wait()
        if process.stdout:
            process.stdout.close()

    if expired.is_set():
        raise SandboxTimeoutError(f"The analysis took longer than {timeout_seconds:g} seconds")
    if status == 125:
        raise SandboxError("The sandbox could not start. Is its image built?")
    if status == 137:
        raise SandboxError("The analysis ran out of memory")
    if status != 0:
        raise SandboxError("The analysis stopped unexpectedly")
    return parse_output(raw)
