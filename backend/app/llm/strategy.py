"""How to ask one model for a query. Each option can be switched on its own in the benchmark."""

from pydantic import BaseModel, ConfigDict, Field


class Strategy(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    examples: int = Field(default=0, ge=0, le=5)


DEFAULT_STRATEGY = Strategy()
