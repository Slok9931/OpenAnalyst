from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.llm.capabilities import ModelCatalog
from app.llm.providers import ProviderSpec
from app.llm.types import Usage

COST_DECIMALS = 8

CostSource = Literal["catalog", "local", "unknown"]


class CostEstimate(BaseModel):
    model_config = ConfigDict(frozen=True)

    amount_usd: float | None = None
    source: CostSource = "unknown"


def estimate_cost(
    spec: ProviderSpec, model: str, usage: Usage, catalog: ModelCatalog
) -> CostEstimate:
    name = model.strip()
    entry = (
        catalog.find(spec.catalog_provider, name)
        if spec.catalog_provider is not None and name
        else None
    )
    if (
        entry is not None
        and entry.input_cost_per_token is not None
        and entry.output_cost_per_token is not None
    ):
        amount = (
            usage.prompt_tokens * entry.input_cost_per_token
            + usage.completion_tokens * entry.output_cost_per_token
        )
        return CostEstimate(amount_usd=round(amount, COST_DECIMALS), source="catalog")
    if spec.runs_locally:
        return CostEstimate(amount_usd=0.0, source="local")
    return CostEstimate()
