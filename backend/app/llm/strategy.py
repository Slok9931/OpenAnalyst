"""How to ask one model for a query. Each option can be switched on its own in the benchmark."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from app.llm.types import LLMConfig


class Strategy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    # "spec" asks for a filled-in form that code turns into SQL. See app/llm/query_spec.py.
    mode: Literal["sql", "spec"] = "sql"
    # How the reply is constrained: not at all, by a JSON schema, or by a forced tool call.
    output: Literal["text", "json_schema", "tool"] = "text"
    # None keeps the provider's own default.
    temperature: float | None = Field(default=None, ge=0, le=2)
    # Repeat the exact column names next to the question.
    list_columns: bool = False
    # Plan hard questions in a separate call first. See app/llm/planner.py.
    plan: bool = False
    # Write this many queries for a hard question and keep the result most of them agree on.
    samples: int = Field(default=1, ge=1, le=7)
    examples: int = Field(default=0, ge=0, le=5)

    def apply_to(self, config: LLMConfig) -> LLMConfig:
        """The settings that hold for every call: routing, writing and explaining."""
        return config.model_copy(update={"temperature": self.temperature})


DEFAULT_STRATEGY = Strategy()
