"""How to ask one model for a query. Each option can be switched on its own in the benchmark."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Strategy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    # "spec" asks for a filled-in form that code turns into SQL. See app/llm/query_spec.py.
    mode: Literal["sql", "spec"] = "sql"
    # How the reply is constrained: not at all, by a JSON schema, or by a forced tool call.
    output: Literal["text", "json_schema", "tool"] = "text"
    examples: int = Field(default=0, ge=0, le=5)


DEFAULT_STRATEGY = Strategy()
