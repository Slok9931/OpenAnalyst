"""Ask a small model first, and a larger one only if the small one fails or is unsure."""

from collections.abc import AsyncIterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

from app.data.query_runner import QueryExecutionError
from app.data.sql_validator import DestructiveSQLError, SQLValidationError
from app.llm.client import LLMClient
from app.llm.errors import LLMCancelledError, LLMError
from app.llm.repair import Attempt, Execute, Outcome, is_empty, write_and_run
from app.llm.replies import SQLGenerationError
from app.llm.strategy import DEFAULT_STRATEGY, Strategy
from app.llm.types import LLMConfig

MIN_AGREEMENT = 0.5


@dataclass(frozen=True)
class Tier:
    client: LLMClient
    config: LLMConfig
    strategy: Strategy = DEFAULT_STRATEGY


def is_confident(outcome: Outcome) -> bool:
    if outcome.result is None or is_empty(outcome.result):
        return False
    return outcome.agreement is None or outcome.agreement >= MIN_AGREEMENT


async def answer_in_tiers(
    tiers: Sequence[Tier],
    *,
    schema_text: str,
    question: str,
    history: Sequence[tuple[str, str]],
    execute: Execute,
    attempts: list[Attempt],
    hidden: Sequence[str] = (),
    columns: Mapping[str, str] | None = None,
) -> AsyncIterator[Literal["fixing", "running", "escalating"] | Outcome]:
    """Like `write_and_run`, but yields "escalating" before it moves on to the next tier.

    An unsure answer is kept, and used if the larger model does no better.
    """
    unsure: Outcome | None = None
    for number, tier in enumerate(tiers):
        last = number == len(tiers) - 1
        if number:
            yield "escalating"
        try:
            async for step in write_and_run(
                tier.client,
                tier.config,
                schema_text=schema_text,
                question=question,
                history=history,
                execute=execute,
                attempts=attempts,
                hidden=hidden,
                strategy=tier.strategy,
                columns=columns,
            ):
                if not isinstance(step, Outcome):
                    yield step
                    continue
                outcome = step.model_copy(update={"tier": number})
                if is_confident(outcome) or (last and unsure is None):
                    yield outcome
                    return
                if unsure is None or (unsure.result is None and outcome.result is not None):
                    unsure = outcome
        except (DestructiveSQLError, LLMCancelledError):
            raise
        except (SQLGenerationError, SQLValidationError, QueryExecutionError, LLMError):
            if last and unsure is None:
                raise
    if unsure is not None:
        yield unsure
