"""Look at an Ollama server, to guide the user through a local setup."""

import os

import httpx
from pydantic import BaseModel, ValidationError

TIMEOUT_SECONDS = 3.0
SMALL_MACHINE_GB = 15


class RecommendedModel(BaseModel):
    name: str
    download_gb: float
    memory_gb: int  # Memory the machine should have for it to run next to other programs.
    accuracy_pct: int  # From docs/benchmarks.md, with the settings the app uses.
    installed: bool = False
    suggested: bool = False


class InstalledModel(BaseModel):
    name: str
    size: int = 0


class OllamaStatus(BaseModel):
    reachable: bool
    installed: list[InstalledModel] = []
    recommended: list[RecommendedModel] = []


class _Tags(BaseModel):
    models: list[InstalledModel] = []


RECOMMENDED = (
    RecommendedModel(name="qwen2.5-coder:1.5b", download_gb=1.0, memory_gb=4, accuracy_pct=69),
    RecommendedModel(name="qwen2.5-coder:3b", download_gb=1.9, memory_gb=8, accuracy_pct=77),
    RecommendedModel(name="qwen2.5-coder:7b", download_gb=4.7, memory_gb=16, accuracy_pct=79),
)


def machine_memory_gb() -> float | None:
    """The memory of the machine the backend runs on, or None if it cannot be read."""
    try:
        return float(os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE") / 1024**3)
    except (AttributeError, OSError, ValueError):  # Windows has no sysconf.
        return None


def recommend(installed: list[InstalledModel], memory_gb: float | None) -> list[RecommendedModel]:
    """Suggest the 3b model unless there is clearly room for the larger one."""
    large = memory_gb is not None and memory_gb >= SMALL_MACHINE_GB
    suggested = "qwen2.5-coder:7b" if large else "qwen2.5-coder:3b"
    names = {model.name for model in installed}
    return [
        model.model_copy(
            update={"installed": model.name in names, "suggested": model.name == suggested}
        )
        for model in RECOMMENDED
    ]


async def check_ollama(
    api_base: str, transport: httpx.AsyncBaseTransport | None = None
) -> OllamaStatus:
    installed: list[InstalledModel] = []
    try:
        async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS, transport=transport) as client:
            response = await client.get(f"{api_base.rstrip('/')}/api/tags")
            response.raise_for_status()
            installed = _Tags.model_validate_json(response.content).models
        reachable = True
    except (httpx.HTTPError, httpx.InvalidURL, ValidationError):
        reachable = False
    return OllamaStatus(
        reachable=reachable,
        installed=installed,
        recommended=recommend(installed, machine_memory_gb()),
    )
