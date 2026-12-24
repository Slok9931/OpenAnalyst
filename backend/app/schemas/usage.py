from datetime import datetime

from pydantic import BaseModel, Field


class UsageTotals(BaseModel):
    calls: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    cost_usd: float = 0.0
    calls_with_unknown_cost: int = 0


class UsageGroup(UsageTotals):
    provider: str
    model: str


class UsageDay(BaseModel):
    date: str = Field(description="The day in UTC, as YYYY-MM-DD. Days without calls are left out")
    calls: int
    total_tokens: int
    cost_usd: float


class UsageSummaryResponse(BaseModel):
    since: datetime | None
    totals: UsageTotals
    groups: list[UsageGroup]
    days: list[UsageDay]
