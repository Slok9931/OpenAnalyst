import asyncio
import statistics
import tempfile
import time
from collections import Counter
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from pathlib import Path
from typing import Any, cast
from uuid import uuid4

from pydantic import BaseModel

from app.api.v1.ask import add_tables, check_and_run, schema_and_columns
from app.data.dataset_checks import build_profile_with_checks
from app.data.duckdb_store import convert_to_parquet
from app.data.query_runner import QueryExecutionError, QueryResult, read_column_types
from app.data.sql_validator import SQLValidationError
from app.data.tables import OtherTable, merge_profiles
from app.llm.capabilities import ModelCatalog
from app.llm.client import LLMClient
from app.llm.diagnostics import diagnose
from app.llm.errors import (
    LLMAuthenticationError,
    LLMConfigurationError,
    LLMConnectionError,
    LLMError,
    LLMModelNotFoundError,
    LLMQuotaExceededError,
)
from app.llm.explanation import explain_result
from app.llm.guardrails import is_destructive_request
from app.llm.repair import Attempt, Outcome
from app.llm.resolver import ResolvedProvider
from app.llm.router import choose_route
from app.llm.strategy import DEFAULT_STRATEGY, Strategy
from app.llm.text_to_sql import SQLGenerationError
from app.llm.tiers import Tier, answer_in_tiers
from app.llm.types import CompletionRequest, CompletionResponse
from app.llm.usage import estimate_cost
from app.llm.vague import find_vague
from benchmarks.failures import Cause, compare_queries
from benchmarks.suite import Difficulty, Question, dataset_path, result_matches

_FATAL_ERRORS = (
    LLMAuthenticationError,
    LLMConfigurationError,
    LLMConnectionError,
    LLMModelNotFoundError,
    LLMQuotaExceededError,
)


class BenchmarkAborted(Exception):
    pass


class Status(StrEnum):
    CORRECT = "correct"
    WRONG = "wrong"
    ERROR = "error"


def _total(costs: Sequence[float | None]) -> float | None:
    """Unknown if any part is unknown."""
    known = [cost for cost in costs if cost is not None]
    return sum(known) if len(known) == len(costs) else None


class QuestionResult(BaseModel):
    id: str
    difficulty: Difficulty
    status: Status
    cause: Cause | None = None  # Why it failed. See benchmarks/failures.py.
    sql: str | None = None
    error: str | None = None
    retries: int = 0
    escalated: bool = False
    latency_seconds: float
    total_tokens: int
    cost_usd: float | None


class ModelReport(BaseModel):
    provider: str
    model: str
    strategy: Strategy = DEFAULT_STRATEGY
    fallback: str | None = None
    run: int = 1  # Which repeat this is.
    results: list[QuestionResult]

    def _count(self, status: Status) -> int:
        return sum(result.status is status for result in self.results)

    @property
    def correct(self) -> int:
        return self._count(Status.CORRECT)

    @property
    def errors(self) -> int:
        return self._count(Status.ERROR)

    @property
    def accuracy(self) -> float:
        return self.correct / len(self.results) if self.results else 0.0

    @property
    def retries(self) -> int:
        return sum(result.retries for result in self.results)

    @property
    def median_latency_seconds(self) -> float:
        return statistics.median(r.latency_seconds for r in self.results) if self.results else 0.0

    @property
    def total_tokens(self) -> int:
        return sum(result.total_tokens for result in self.results)

    @property
    def cost_usd(self) -> float | None:
        return _total([result.cost_usd for result in self.results])

    def score(self, *, vague: bool) -> tuple[int, int]:
        """(passed, total) of the vague questions, or of the ones with a correct answer."""
        chosen = [r for r in self.results if (r.difficulty is Difficulty.AMBIGUOUS) is vague]
        return sum(r.status is Status.CORRECT for r in chosen), len(chosen)

    def causes(self) -> dict[str, int]:
        found = Counter(r.cause.value for r in self.results if r.cause is not None)
        return dict(found.most_common())

    def by_difficulty(self) -> dict[Difficulty, tuple[int, int]]:
        total = Counter(result.difficulty for result in self.results)
        passed = Counter(r.difficulty for r in self.results if r.status is Status.CORRECT)
        return {level: (passed[level], total[level]) for level in Difficulty if total[level]}

    def summary(self) -> dict[str, Any]:
        return {
            "questions": len(self.results),
            "correct": self.correct,
            "errors": self.errors,
            "accuracy": self.accuracy,
            "retries": self.retries,
            "escalated": sum(result.escalated for result in self.results),
            "median_latency_seconds": self.median_latency_seconds,
            "total_tokens": self.total_tokens,
            "cost_usd": self.cost_usd,
            "by_difficulty": {
                level.value: {"correct": passed, "total": total}
                for level, (passed, total) in self.by_difficulty().items()
            },
            "causes": self.causes(),
        }


class _MeteredClient:
    def __init__(self, inner: LLMClient, target: ResolvedProvider, catalog: ModelCatalog) -> None:
        self.inner = inner
        self.target = target
        self.catalog = catalog
        self.total_tokens = 0
        self.costs: list[float | None] = []

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        response = await self.inner.complete(request)
        cost = estimate_cost(self.target.spec, self.target.model, response.usage, self.catalog)
        self.total_tokens += response.usage.total_tokens
        self.costs.append(cost.amount_usd)
        return response

    @property
    def cost_usd(self) -> float | None:
        return _total(self.costs)


@dataclass(frozen=True)
class PreparedDataset:
    path: Path
    profile: dict[str, Any] | None


def prepare_datasets(names: Sequence[str], directory: Path) -> dict[str, PreparedDataset]:
    prepared = {}
    for name in sorted(set(names)):
        path = convert_to_parquet(dataset_path(name), "csv", directory / f"{name}.parquet").path
        prepared[name] = PreparedDataset(path, build_profile_with_checks(path))
    return prepared


@dataclass
class _Answer:
    status: Status = Status.WRONG
    sql: str | None = None
    error: str | None = None
    tier: int = 0
    asked: bool = False
    refused: bool = False


@dataclass(frozen=True)
class Contender:
    """A model and how it is asked."""

    target: ResolvedProvider
    strategy: Strategy = DEFAULT_STRATEGY


async def _answer(
    tiers: Sequence[Tier],
    question: Question,
    dataset: PreparedDataset,
    attempts: list[Attempt],
    answer: _Answer,
    *,
    explain: bool,
    also: Mapping[str, PreparedDataset],
) -> None:
    if is_destructive_request(question.question):
        return
    schema, columns, _ = await asyncio.to_thread(
        schema_and_columns, dataset.path, dataset.profile, question.question, None, None
    )
    others = {
        name: OtherTable(uuid4(), name, item.path, read_column_types(item.path), item.profile)
        for name, item in also.items()
    }
    known = dataset.profile or {}
    if others:
        schema, _ = await asyncio.to_thread(
            add_tables, schema, question.dataset, dataset.path, columns, others, question.question
        )
        known = merge_profiles(known, [table.profile for table in others.values()])
    if find_vague(question.question, known):
        answer.asked = True
        answer.status = Status.CORRECT if question.expects_clarification else Status.WRONG
        return
    route = await choose_route(
        tiers[0].client,
        tiers[0].config,
        schema_text=schema,
        question=question.question,
        history=[],
        allow_python=False,
        allow_clarify=True,
        several_tables=bool(others),
    )
    if route.kind == "clarify":
        answer.asked = True
        answer.status = Status.CORRECT if question.expects_clarification else Status.WRONG
        return

    async def execute(candidate: str) -> tuple[str, QueryResult]:
        return await asyncio.to_thread(check_and_run, candidate, columns, dataset.path, others)

    outcome = Outcome()
    async for step in answer_in_tiers(
        tiers,
        schema_text=schema,
        question=question.question,
        history=[],
        execute=execute,
        attempts=attempts,
        hidden=(str(dataset.path.resolve()), str(dataset.path)),
        columns=columns,
    ):
        if isinstance(step, Outcome):
            outcome = step
        elif step == "escalating":
            answer.tier += 1
    if outcome.sql is None or outcome.result is None:
        answer.refused = True
        return
    answer.sql = outcome.sql
    if question.rows is not None and result_matches(
        question.rows, outcome.result.rows, ordered=question.ordered
    ):
        answer.status = Status.CORRECT
    answer.tier = outcome.tier
    if not explain:
        return
    await explain_result(
        tiers[outcome.tier].client,
        tiers[outcome.tier].config,
        question=question.question,
        sql=outcome.sql,
        result=outcome.result,
    )


def _cause(question: Question, answer: _Answer) -> Cause | None:
    if answer.status is Status.CORRECT:
        return None
    if answer.status is Status.ERROR:
        return Cause.PROVIDER_ERROR
    if question.expects_clarification:
        return Cause.DID_NOT_ASK
    if answer.asked:
        return Cause.ASKED_NEEDLESSLY
    if answer.refused:
        return Cause.REFUSED
    if answer.sql is None or question.sql is None:
        return Cause.QUERY_FAILED
    return compare_queries(question.sql, answer.sql)


async def run_question(
    client: LLMClient,
    contenders: Sequence[Contender],
    catalog: ModelCatalog,
    question: Question,
    dataset: PreparedDataset,
    *,
    explain: bool = True,
    also: Mapping[str, PreparedDataset] | None = None,
) -> QuestionResult:
    metered = [_MeteredClient(client, item.target, catalog) for item in contenders]
    several = {"several_tables": bool(also)}
    tiers = [
        Tier(
            cast(LLMClient, meter),
            item.strategy.apply_to(item.target.config),
            item.strategy.model_copy(update=several),
        )
        for meter, item in zip(metered, contenders, strict=True)
    ]
    attempts: list[Attempt] = []
    answer = _Answer()
    started = time.perf_counter()
    try:
        await _answer(tiers, question, dataset, attempts, answer, explain=explain, also=also or {})
    except LLMError as exc:
        target = contenders[answer.tier].target
        diagnosis = diagnose(
            exc,
            target.spec,
            model=target.model,
            timeout_seconds=target.config.timeout_seconds,
        )
        if isinstance(exc, _FATAL_ERRORS):
            raise BenchmarkAborted(diagnosis.message) from None
        answer.status, answer.error = Status.ERROR, diagnosis.message
    except (SQLGenerationError, SQLValidationError, QueryExecutionError) as exc:
        answer.error = str(exc).replace(str(dataset.path), "dataset")
    return QuestionResult(
        id=question.id,
        difficulty=question.difficulty,
        status=answer.status,
        cause=_cause(question, answer),
        sql=answer.sql or (attempts[-1].sql if attempts else None),
        error=answer.error,
        retries=max(sum(not attempt.sample for attempt in attempts) - 1, 0),
        latency_seconds=round(time.perf_counter() - started, 3),
        escalated=answer.tier > 0,
        total_tokens=sum(meter.total_tokens for meter in metered),
        cost_usd=_total([meter.cost_usd for meter in metered]),
    )


async def run_model(
    client: LLMClient,
    target: ResolvedProvider,
    catalog: ModelCatalog,
    questions: Sequence[Question],
    *,
    strategy: Strategy = DEFAULT_STRATEGY,
    fallback: Contender | None = None,
    explain: bool = True,
    delay_seconds: float = 0.0,
    run: int = 1,
    on_result: Callable[[QuestionResult], None] | None = None,
) -> ModelReport:
    contenders = [Contender(target, strategy), *([fallback] if fallback else [])]
    results: list[QuestionResult] = []
    with tempfile.TemporaryDirectory() as directory:
        datasets = prepare_datasets(
            [name for q in questions for name in (q.dataset, *q.also)], Path(directory)
        )
        for index, question in enumerate(questions):
            if index and delay_seconds:
                await asyncio.sleep(delay_seconds)
            result = await run_question(
                client,
                contenders,
                catalog,
                question,
                datasets[question.dataset],
                explain=explain,
                also={name: datasets[name] for name in question.also},
            )
            results.append(result)
            if on_result:
                on_result(result)
    return ModelReport(
        provider=target.spec.id,
        model=target.model,
        strategy=strategy,
        fallback=f"{fallback.target.spec.id}/{fallback.target.model}" if fallback else None,
        run=run,
        results=results,
    )
