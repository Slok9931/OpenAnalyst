"""How to ask one model for a query. Each option can be switched on its own in the benchmark."""

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.llm.capabilities import ModelCapabilities
from app.llm.providers import ProviderSpec
from app.llm.types import LLMConfig

SMALL_MODEL_SIZE = 9.0


class Strategy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    # "spec" asks for a filled-in form that code turns into SQL. See app/llm/query_spec.py.
    mode: Literal["sql", "spec"] = "sql"
    # How the reply is constrained: not at all, by a JSON schema, or by a forced tool call.
    output: Literal["text", "json_schema", "tool"] = "text"
    # None keeps the provider's own default.
    temperature: float | None = Field(default=None, ge=0, le=2)
    # Turn off hidden reasoning, which can take minutes per call on a laptop.
    disable_thinking: bool = False
    # Repeat the exact column names next to the question.
    list_columns: bool = False
    # Plan hard questions in a separate call first. See app/llm/planner.py.
    plan: bool = False
    # Write this many queries for a hard question and keep the result most of them agree on.
    samples: int = Field(default=1, ge=1, le=7)
    examples: int = Field(default=0, ge=0, le=5)

    def apply_to(self, config: LLMConfig) -> LLMConfig:
        """The settings that hold for every call: routing, writing and explaining."""
        return config.model_copy(
            update={"temperature": self.temperature, "disable_thinking": self.disable_thinking}
        )


DEFAULT_STRATEGY = Strategy()


def model_size(model: str) -> float | None:
    """Billions of parameters, if the name says so: 8 for "llama3.1:8b"."""
    found = re.findall(r"(?<![\w.])(?:e)?(\d+(?:\.\d+)?)b(?![a-z0-9])", model.lower())
    return float(found[-1]) if found else None


def choose_strategy(spec: ProviderSpec, model: str, capabilities: ModelCapabilities) -> Strategy:
    """The profile of a model, from what is known about its size and features.

    The choices follow the measurements in docs/benchmarks.md. Benchmark a change before
    shipping it.
    """
    size = model_size(model)
    small = size <= SMALL_MODEL_SIZE if size is not None else spec.runs_locally
    output: Literal["text", "json_schema", "tool"] = "text"
    if capabilities.supports_json_schema:
        output = "json_schema"
    elif capabilities.supports_tool_calling:
        output = "tool"
    common = Strategy(
        output=output,
        temperature=0.0,
        examples=3,
        list_columns=True,
        disable_thinking=spec.id == "ollama" and not model.startswith("gpt-oss"),
    )
    if not small:
        return common
    mode: Literal["sql", "spec"] = "spec" if output != "text" else "sql"
    return common.model_copy(update={"mode": mode, "plan": True})
