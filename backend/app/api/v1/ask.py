"""Ask a question about a dataset. The answer is streamed as server-sent events.

Events, in order: `conversation`, `stage` (planning, writing_sql, running, explaining), `sql`, `result`,
`chart`, `assumptions`, `answer`, `done`. The `fixing` stage means a failed or empty query is being retried,
and `escalating` that the fallback model takes over.
Python analysis sends `code` and `python` in place of `sql`, `result` and `chart`. A failure ends the stream with `error` instead of `done`.
The question is saved at the start and the reply at the end.
"""

import asyncio
import json
import logging
import threading
import time
from collections.abc import AsyncIterator, Awaitable, Callable
from pathlib import Path
from typing import Any, cast
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api.v1.providers import (
    LLM,
    AppSettings,
    AuthenticatedUser,
    Catalog,
    DatabaseSession,
    OptionalEncryptor,
)
from app.data.assumptions import describe_assumptions
from app.data.conversations import (
    add_message,
    create_conversation,
    get_owned_conversation,
    pending_clarification,
    recent_turns,
)
from app.data.dataset_checks import build_profile_with_checks
from app.data.feedback import own_examples
from app.data.query_runner import (
    QueryExecutionError,
    QueryMemoryError,
    QueryResult,
    QueryTimeoutError,
    read_column_types,
    run_query,
)
from app.data.schema_summary import WIDE_TABLE_COLUMNS, build_schema_text
from app.data.sql_validator import DestructiveSQLError, SQLValidationError, validate_sql
from app.data.visualization import visualize
from app.llm.call_log import record_llm_call
from app.llm.cancellation import run_cancellable
from app.llm.capabilities import ModelCatalog
from app.llm.client import LLMClient
from app.llm.diagnostics import diagnose
from app.llm.errors import (
    LLMCancelledError,
    LLMConfigurationError,
    LLMConfigurationNotFoundError,
    LLMError,
)
from app.llm.explanation import explain_result
from app.llm.guardrails import (
    DESTRUCTIVE_REFUSAL,
    HIDDEN_VALUES_WARNING,
    hide_instructions,
    is_destructive_request,
)
from app.llm.python_analysis import PythonGenerationError, generate_python
from app.llm.repair import Attempt, Outcome
from app.llm.resolver import ResolvedProvider, resolve_llm_target
from app.llm.router import choose_route
from app.llm.strategy import choose_strategy
from app.llm.text_to_sql import MAX_QUESTION_CHARS, TABLE_NAME, SQLGenerationError
from app.llm.tiers import Tier, answer_in_tiers
from app.llm.trace import Trace
from app.llm.types import CompletionRequest, CompletionResponse, Usage
from app.llm.usage import estimate_cost
from app.models import Dataset
from app.sandbox.executor import SandboxError, SandboxOutput, run_python
from app.schemas.ask import AskRequest, QueryRequest, QueryResponse

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/datasets", tags=["ask"])

MAX_RUNNING_QUERIES = 4
QUEUE_TIMEOUT_SECONDS = 10.0
MAX_SAVED_ROWS = 200
_query_slots = threading.BoundedSemaphore(MAX_RUNNING_QUERIES)


_sandbox_slots = threading.BoundedSemaphore(2)


class ServerBusy(Exception):
    pass


class _RecordingClient:
    """Cancel model calls when the browser leaves, and record the usage of each one."""

    def __init__(
        self,
        client: LLMClient,
        target: ResolvedProvider,
        *,
        db: Session,
        owner_id: UUID,
        catalog: ModelCatalog,
        conversation_id: UUID,
        trace: Trace,
        is_disconnected: Callable[[], Awaitable[bool]],
    ) -> None:
        self.client = client
        self.target = target
        self.db = db
        self.owner_id = owner_id
        self.catalog = catalog
        self.conversation_id = conversation_id
        self.trace = trace
        self.is_disconnected = is_disconnected
        self.purpose = "sql_generation"
        self.total_tokens = 0
        self.costs: list[float | None] = []

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        started = time.perf_counter()
        try:
            response = await run_cancellable(self.client.complete(request), self.is_disconnected)
        except LLMCancelledError:
            raise
        except LLMError as exc:
            self._record(Usage(), started, error_code=type(exc).__name__)
            self._trace(request, started, error=type(exc).__name__)
            raise
        self._record(response.usage, started)
        self._trace(request, started, response=response)
        return response

    def _trace(
        self,
        request: CompletionRequest,
        started: float,
        response: CompletionResponse | None = None,
        error: str | None = None,
    ) -> None:
        self.trace.call(
            self.purpose,
            self.target.model,
            request,
            latency_ms=round((time.perf_counter() - started) * 1000),
            response=response,
            error=error,
        )

    def _record(self, usage: Usage, started: float, error_code: str | None = None) -> None:
        cost = estimate_cost(self.target.spec, self.target.model, usage, self.catalog)
        if error_code is None:
            self.total_tokens += usage.total_tokens
            self.costs.append(cost.amount_usd)
        try:
            record_llm_call(
                self.db,
                owner_id=self.owner_id,
                provider=self.target.spec.id,
                model=self.target.model,
                purpose=self.purpose,
                conversation_id=self.conversation_id,
                usage=usage,
                cost=cost,
                latency_ms=round((time.perf_counter() - started) * 1000),
                status="success" if error_code is None else "error",
                error_code=error_code,
            )
        except SQLAlchemyError:
            self.db.rollback()
            logger.warning("Could not record usage", extra={"purpose": self.purpose})


def _event(name: str, data: dict[str, Any]) -> str:
    return f"event: {name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _schema_and_columns(
    path: Path,
    profile: dict[str, Any] | None,
    question: str,
    descriptions: dict[str, str] | None,
    metrics: dict[str, str] | None,
) -> tuple[str, dict[str, str], int]:
    profile = profile or build_profile_with_checks(path)
    if profile is None:
        raise QueryExecutionError("The dataset could not be profiled")
    columns = read_column_types(path)
    profile, hidden = hide_instructions(profile, keep=columns)
    schema = build_schema_text(
        profile,
        table_name=TABLE_NAME,
        question=question,
        column_descriptions=descriptions,
        metrics=metrics,
        max_columns=WIDE_TABLE_COLUMNS,
    )
    return schema, columns, hidden


def run_limited(sql: str, path: Path) -> QueryResult:
    if not _query_slots.acquire(timeout=QUEUE_TIMEOUT_SECONDS):
        raise ServerBusy
    try:
        return run_query(sql, path, table_name=TABLE_NAME)
    finally:
        _query_slots.release()


def _run_code(code: str, path: Path) -> SandboxOutput:
    if not _sandbox_slots.acquire(timeout=QUEUE_TIMEOUT_SECONDS):
        raise ServerBusy
    try:
        return run_python(code, path)
    finally:
        _sandbox_slots.release()


@router.post("/{dataset_id}/ask", response_class=StreamingResponse)
async def ask_dataset(
    dataset_id: UUID,
    body: AskRequest,
    http_request: Request,
    db: DatabaseSession,
    user: AuthenticatedUser,
    settings: AppSettings,
    encryptor: OptionalEncryptor,
    llm: LLM,
    catalog: Catalog,
) -> StreamingResponse:
    dataset = db.get(Dataset, dataset_id)
    if dataset is None or dataset.owner_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dataset not found")
    path = Path(dataset.storage_path)
    if not path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dataset file not found")
    try:
        targets = [
            resolve_llm_target(
                selection,
                db=db,
                owner_id=user.id,
                key_storage_mode=settings.key_storage_mode,
                encryptor=encryptor,
            )
            for selection in (body.provider, body.fallback)
            if selection is not None
        ]
    except LLMConfigurationNotFoundError as exc:
        raise HTTPException(status_code=404, detail=exc.message) from None
    except LLMConfigurationError as exc:
        raise HTTPException(status_code=422, detail=exc.message) from None

    question = body.question.strip()
    history: list[tuple[str, str]] = []
    conversation_id = body.conversation_id
    if conversation_id is not None:
        conversation = get_owned_conversation(db, conversation_id, user.id)
        if conversation is None or conversation.dataset_id != dataset_id:
            raise HTTPException(status_code=404, detail="Conversation not found")
        history = recent_turns(db, conversation_id)
    pending = pending_clarification(db, conversation_id) if conversation_id else None
    typed = question
    if pending:
        asked_about, asked = pending
        question = f"{asked_about}\nYou asked: {asked}\nAnswer: {typed}"[:MAX_QUESTION_CHARS]

    profile, descriptions, metrics = dataset.profile, dataset.column_descriptions, dataset.metrics
    if conversation_id is None:
        conversation_id = create_conversation(
            db, owner_id=user.id, dataset_id=dataset_id, title=question
        )
    saved_id = conversation_id
    add_message(db, saved_id, role="user", content=typed)

    keys = [target.config.api_key for target in targets]
    trace = Trace(tuple(key.get_secret_value() for key in keys if key))
    clients = [
        _RecordingClient(
            llm,
            target,
            db=db,
            owner_id=user.id,
            catalog=catalog,
            conversation_id=saved_id,
            trace=trace,
            is_disconnected=http_request.is_disconnected,
        )
        for target in targets
    ]
    learned = own_examples(db, user.id)
    tiers = []
    for client, target in zip(clients, targets, strict=True):
        strategy = choose_strategy(target.spec, target.model)
        strategy = strategy.model_copy(update={"own_examples": learned})
        config = strategy.apply_to(target.config)
        tiers.append(Tier(cast(LLMClient, client), config, strategy))

    def purpose(name: str) -> None:
        for client in clients:
            client.purpose = name

    def usage() -> dict[str, Any]:
        costs = [cost for client in clients for cost in client.costs]
        known = [cost for cost in costs if cost is not None]
        return {
            "total_tokens": sum(client.total_tokens for client in clients),
            "cost_usd": sum(known) if len(known) == len(costs) else None,
        }

    reply_id: UUID | None = None

    def save(content: str, sql: str | None, metadata: dict[str, Any]) -> None:
        nonlocal reply_id
        if pending:
            metadata = {**metadata, "full_question": question}
        metadata = {**metadata, "trace": trace.export()}
        try:
            reply_id = add_message(
                db, saved_id, role="assistant", content=content, sql=sql, metadata=metadata
            )
        except SQLAlchemyError:
            db.rollback()
            logger.warning("Could not save the reply")

    attempts: list[Attempt] = []

    def tried() -> list[dict[str, Any]]:
        return [
            {
                key: trace.clean(value) if isinstance(value, str) else value
                for key, value in attempt.model_dump().items()
            }
            for attempt in attempts
        ]

    def fail(code: str, message: str, sql: str | None = None) -> str:
        sql = sql or (attempts[-1].sql if attempts else None)
        save(message, sql, {"error": code, "attempts": tried()})
        return _event("error", {"code": code, "message": message, "sql": sql})

    def done() -> str:
        message_id = str(reply_id) if reply_id else None
        return _event("done", {**usage(), "message_id": message_id})

    def stage(name: str) -> str:
        trace.stage(name)
        return _event("stage", {"stage": name})

    async def events() -> AsyncIterator[str]:
        sql: str | None = None
        active = 0
        try:
            yield _event("conversation", {"id": str(saved_id)})
            if is_destructive_request(typed):
                save(DESTRUCTIVE_REFUSAL, None, {"from_model": False})
                yield _event("answer", {"text": DESTRUCTIVE_REFUSAL, "from_model": False})
                yield done()
                return
            yield stage("planning")
            schema, columns, hidden = await asyncio.to_thread(
                _schema_and_columns, path, profile, question, descriptions, metrics
            )

            if hidden:
                logger.warning("Instruction-like values hidden", extra={"count": hidden})
                yield _event("warning", {"message": HIDDEN_VALUES_WARNING})

            purpose("routing")
            route = await choose_route(
                tiers[0].client,
                tiers[0].config,
                schema_text=schema,
                question=question,
                history=history,
                allow_python=settings.python_analysis_enabled,
                allow_clarify=pending is None,  # Never ask twice in a row.
            )
            if route.kind == "clarify":
                save(route.question, None, {"clarification": True, "full_question": question})
                yield _event("answer", {"text": route.question, "from_model": True})
                yield done()
                return

            if route.kind == "python":
                purpose("python_generation")
                yield stage("writing_code")
                code = await generate_python(
                    tiers[0].client, tiers[0].config, schema_text=schema, question=question
                )
                yield _event("code", {"code": code})
                yield stage("running")
                output = await asyncio.to_thread(_run_code, code, path)
                if output.error:
                    save(output.error, None, {"error": "python_error", "code": code})
                    yield _event("error", {"code": "python_error", "message": output.error})
                    return
                python = output.model_dump()
                for table in python["tables"]:
                    table["rows"] = table["rows"][:MAX_SAVED_ROWS]
                text = "\n".join(output.texts) or "The results are shown below."
                yield _event("python", python)
                save(text, None, {"code": code, "python": python, "usage": usage()})
                yield _event("answer", {"text": text, "from_model": True})
                yield done()
                return

            purpose("sql_generation")
            yield stage("writing_sql")

            async def execute(candidate: str) -> tuple[str, QueryResult]:
                safe = await asyncio.to_thread(
                    validate_sql, candidate, columns, table_name=TABLE_NAME
                )
                return safe, await asyncio.to_thread(run_limited, safe, path)

            outcome = Outcome()
            async for step in answer_in_tiers(
                tiers,
                schema_text=schema,
                question=question,
                history=history,
                execute=execute,
                attempts=attempts,
                hidden=(str(path.resolve()), str(path)),
                columns=columns,
            ):
                if isinstance(step, Outcome):
                    outcome = step
                    active = step.tier
                else:
                    if step == "fixing":
                        purpose("sql_repair")
                    elif step == "escalating":
                        active += 1
                        purpose("sql_escalation")
                    yield stage(step)
            logger.info(
                "SQL attempts",
                extra={"attempts": len(attempts), "answered": outcome.result is not None},
            )

            if outcome.sql is None or outcome.result is None:
                save(outcome.refusal or "", None, {"from_model": True, "attempts": tried()})
                yield _event("answer", {"text": outcome.refusal, "from_model": True})
                yield done()
                return
            sql, result = outcome.sql, outcome.result
            yield _event("sql", {"sql": sql})

            yield _event("result", result.model_dump())
            chart = visualize(result).model_dump()
            yield _event("chart", chart)
            assumptions = [
                item.model_dump()
                for item in describe_assumptions(sql, profile, returned_rows=len(result.rows))
            ]
            yield _event("assumptions", {"items": assumptions})

            yield stage("explaining")
            purpose("explanation")
            answer = await explain_result(
                tiers[active].client,
                tiers[active].config,
                question=question,
                sql=sql,
                result=result,
            )
            saved = result.model_dump()
            saved["rows"] = saved["rows"][:MAX_SAVED_ROWS]
            save(
                answer.text,
                sql,
                {
                    "result": saved,
                    "row_count": len(result.rows),
                    "chart": chart,
                    "assumptions": assumptions,
                    "from_model": answer.from_model,
                    "usage": usage(),
                    "attempts": tried(),
                    "model": targets[active].model,
                },
            )
            yield _event("answer", {"text": answer.text, "from_model": answer.from_model})
            yield done()
        except LLMCancelledError:
            return
        except LLMError as exc:
            target = targets[active]
            diagnosis = diagnose(
                exc,
                target.spec,
                model=target.model,
                timeout_seconds=target.config.timeout_seconds,
            )
            yield fail(diagnosis.code, diagnosis.message)
        except (PythonGenerationError, SandboxError) as exc:
            yield fail("python_error", str(exc))
        except SQLGenerationError as exc:
            yield fail("no_sql", f"{exc}. Try rephrasing the question.")
        except DestructiveSQLError:
            yield fail("refused", DESTRUCTIVE_REFUSAL)
        except SQLValidationError as exc:
            yield fail("invalid_sql", str(exc), sql)
        except QueryTimeoutError as exc:
            yield fail("query_timeout", str(exc), sql)
        except QueryMemoryError as exc:
            yield fail("query_memory", str(exc), sql)
        except QueryExecutionError:
            logger.warning("Query failed", exc_info=True)
            yield fail("query_failed", "The query could not be run", sql)
        except ServerBusy:
            yield fail("busy", "The server is busy. Try again shortly.", sql)
        except Exception:
            logger.exception("Ask failed")
            yield fail("internal_error", "An internal error occurred")

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/{dataset_id}/query", response_model=QueryResponse)
def run_edited_sql(
    dataset_id: UUID, body: QueryRequest, db: DatabaseSession, user: AuthenticatedUser
) -> QueryResponse:
    """Run SQL the user edited. It passes the same checks as model-written SQL."""
    dataset = db.get(Dataset, dataset_id)
    if dataset is None or dataset.owner_id != user.id:
        raise HTTPException(status_code=404, detail="Dataset not found")
    path = Path(dataset.storage_path)
    if not path.exists():
        raise HTTPException(status_code=404, detail="Dataset file not found")
    try:
        sql = validate_sql(body.sql, read_column_types(path), table_name=TABLE_NAME)
        result = run_limited(sql, path)
    except (SQLValidationError, QueryTimeoutError, QueryMemoryError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    except QueryExecutionError:
        raise HTTPException(status_code=422, detail="The query could not be run") from None
    except ServerBusy:
        raise HTTPException(status_code=503, detail="The server is busy") from None
    return QueryResponse(
        sql=sql,
        result=result,
        chart=visualize(result),
        assumptions=describe_assumptions(sql, dataset.profile, returned_rows=len(result.rows)),
    )
