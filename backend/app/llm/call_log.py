from datetime import datetime
from uuid import UUID

from sqlalchemy import case, func, select
from sqlalchemy.orm import Session

from app.llm.types import Usage
from app.llm.usage import CostEstimate
from app.models import LLMCall
from app.schemas.usage import UsageDay, UsageGroup, UsageTotals


def record_llm_call(
    db: Session,
    *,
    owner_id: UUID,
    provider: str,
    model: str,
    purpose: str,
    usage: Usage,
    cost: CostEstimate,
    latency_ms: int | None,
    conversation_id: UUID | None = None,
    status: str = "success",
    error_code: str | None = None,
) -> LLMCall:
    record = LLMCall(
        owner_id=owner_id,
        conversation_id=conversation_id,
        provider=provider,
        model=model,
        purpose=purpose,
        status=status,
        error_code=error_code,
        prompt_tokens=usage.prompt_tokens,
        completion_tokens=usage.completion_tokens,
        total_tokens=usage.total_tokens,
        tokens_estimated=usage.estimated,
        cost_usd=cost.amount_usd,
        cost_source=cost.source,
        latency_ms=latency_ms,
    )
    db.add(record)
    db.commit()  # Reading it back would take a connection again, and keep it.
    return record


def summarize_usage(
    db: Session, owner_id: UUID, since: datetime | None = None
) -> tuple[UsageTotals, list[UsageGroup]]:
    statement = (
        select(
            LLMCall.provider,
            LLMCall.model,
            func.count(LLMCall.id),
            func.coalesce(func.sum(LLMCall.prompt_tokens), 0),
            func.coalesce(func.sum(LLMCall.completion_tokens), 0),
            func.coalesce(func.sum(LLMCall.total_tokens), 0),
            func.coalesce(func.sum(LLMCall.cost_usd), 0.0),
            func.coalesce(func.sum(case((LLMCall.cost_usd.is_(None), 1), else_=0)), 0),
        )
        .where(LLMCall.owner_id == owner_id)
        .group_by(LLMCall.provider, LLMCall.model)
        .order_by(LLMCall.provider, LLMCall.model)
    )
    if since is not None:
        statement = statement.where(LLMCall.created_at >= since)
    groups = [
        UsageGroup(
            provider=provider,
            model=model,
            calls=int(calls),
            prompt_tokens=int(prompt),
            completion_tokens=int(completion),
            total_tokens=int(total),
            cost_usd=round(float(cost), 8),
            calls_with_unknown_cost=int(unknown),
        )
        for provider, model, calls, prompt, completion, total, cost, unknown in db.execute(
            statement
        )
    ]
    totals = UsageTotals(
        calls=sum(group.calls for group in groups),
        prompt_tokens=sum(group.prompt_tokens for group in groups),
        completion_tokens=sum(group.completion_tokens for group in groups),
        total_tokens=sum(group.total_tokens for group in groups),
        cost_usd=round(sum(group.cost_usd for group in groups), 8),
        calls_with_unknown_cost=sum(group.calls_with_unknown_cost for group in groups),
    )
    return totals, groups


def usage_by_day(db: Session, owner_id: UUID, since: datetime | None = None) -> list[UsageDay]:
    day = func.date(LLMCall.created_at)
    statement = (
        select(
            day,
            func.count(LLMCall.id),
            func.coalesce(func.sum(LLMCall.total_tokens), 0),
            func.coalesce(func.sum(LLMCall.cost_usd), 0.0),
        )
        .where(LLMCall.owner_id == owner_id)
        .group_by(day)
        .order_by(day)
    )
    if since is not None:
        statement = statement.where(LLMCall.created_at >= since)
    return [
        UsageDay(
            date=str(date),
            calls=int(calls),
            total_tokens=int(tokens),
            cost_usd=round(float(cost), 8),
        )
        for date, calls, tokens, cost in db.execute(statement)
    ]
