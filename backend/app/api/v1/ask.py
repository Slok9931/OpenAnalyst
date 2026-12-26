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
from collections.abc import AsyncIterator, Mapping
from pathlib import Path
from typing import Any, cast
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy.exc import SQLAlchemyError

from app.api.v1.limits import counts_as_query
from app.api.v1.providers import (
    LLM,
    AppSettings,
    AuthenticatedUser,
    Catalog,
    DatabaseSession,
    OptionalEncryptor,
)
from app.api.v1.tables import choose_tables, load_tables
from app.core.quotas import QuotaExceeded, sandbox_seconds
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
from app.data.metrics import metrics_for
from app.data.pii import Masker
from app.data.query_runner import (
    QueryExecutionError,
    QueryMemoryError,
    QueryResult,
    QueryTimeoutError,
    read_column_types,
    run_query,
)
from app.data.schema_summary import WIDE_TABLE_COLUMNS, build_schema_text
from app.data.sql_validator import (
    DestructiveSQLError,
    SQLValidationError,
    plain_message,
    validate_sql,
)
from app.data.tables import OtherTable, find_links, join_text, merge_profiles, used_tables
from app.data.visualization import visualize
from app.llm.client import LLMClient
from app.llm.diagnostics import diagnose
from app.llm.errors import (
    LLMCancelledError,
    LLMConfigurationError,
    LLMConfigurationNotFoundError,
    LLMError,
)
from app.llm.explanation import explain_result, summarize
from app.llm.guardrails import (
    DESTRUCTIVE_REFUSAL,
    HIDDEN_VALUES_WARNING,
    hide_instructions,
    is_destructive_request,
)
from app.llm.masking import MaskingClient
from app.llm.python_analysis import PythonGenerationError, generate_python
from app.llm.recording import RecordingClient
from app.llm.repair import Attempt, Outcome
from app.llm.resolver import ResolvedProvider, resolve_llm_target
from app.llm.router import choose_route
from app.llm.strategy import choose_strategy
from app.llm.text_to_sql import MAX_QUESTION_CHARS, TABLE_NAME, SQLGenerationError
from app.llm.tiers import Tier, answer_in_tiers
from app.llm.trace import Trace
from app.llm.vague import find_vague
from app.models import Dataset
from app.sandbox.executor import SandboxError, SandboxOutput, run_python
from app.schemas.ask import AskRequest, QueryRequest, QueryResponse

logger = logging.getLogger(__name__)
PLAIN_SUMMARY = "The result below is complete, and its summary was written without the model."

router = APIRouter(prefix="/datasets", tags=["ask"])

MAX_RUNNING_QUERIES = 4
QUEUE_TIMEOUT_SECONDS = 10.0
MAX_SAVED_ROWS = 200
_query_slots = threading.BoundedSemaphore(MAX_RUNNING_QUERIES)


_sandbox_slots = threading.BoundedSemaphore(2)


class ServerBusy(Exception):
    pass


def sse_event(name: str, data: dict[str, Any]) -> str:
    return f"event: {name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def schema_and_columns(
    path: Path,
    profile: dict[str, Any] | None,
    question: str,
    descriptions: dict[str, str] | None,
    metrics: dict[str, str] | None,
    masker: Masker | None = None,
    table_name: str = TABLE_NAME,
) -> tuple[str, dict[str, str], int]:
    profile = profile or build_profile_with_checks(path)
    if profile is None:
        raise QueryExecutionError("The dataset could not be profiled")
    columns = read_column_types(path)
    profile, hidden = hide_instructions(profile, keep=columns)
    if masker:
        profile = masker.profile(profile)
    schema = build_schema_text(
        profile,
        table_name=table_name,
        question=question,
        column_descriptions=descriptions,
        metrics=metrics,
        max_columns=WIDE_TABLE_COLUMNS,
    )
    return schema, columns, hidden


def add_tables(
    schema: str,
    title: str,
    path: Path,
    columns: dict[str, str],
    others: Mapping[str, OtherTable],
    question: str,
) -> tuple[str, int]:
    """The schema with the other tables and how they join. Also counts hidden instructions."""
    parts, hidden = [schema], 0
    for name, table in others.items():
        text, _, count = schema_and_columns(
            table.path,
            dict(table.profile) if table.profile else None,
            question,
            dict(table.descriptions) if table.descriptions else None,
            None,
            table_name=name,
        )
        parts.append(text)
        hidden += count
    links = find_links((TABLE_NAME, path, columns), others)
    return "\n\n".join([*parts, join_text(title, others, links)]), hidden


def run_limited(sql: str, path: Path, others: Mapping[str, Path] | None = None) -> QueryResult:
    if not _query_slots.acquire(timeout=QUEUE_TIMEOUT_SECONDS):
        raise ServerBusy
    try:
        return run_query(sql, path, table_name=TABLE_NAME, others=others)
    finally:
        _query_slots.release()


def check_and_run(
    sql: str, columns: dict[str, str], path: Path, others: Mapping[str, OtherTable]
) -> tuple[str, QueryResult]:
    safe = validate_sql(
        sql,
        columns,
        table_name=TABLE_NAME,
        others={name: table.columns for name, table in others.items()},
    )
    return safe, run_limited(safe, path, {name: table.path for name, table in others.items()})


async def execute_sql(
    candidate: str,
    columns: dict[str, str],
    path: Path,
    masker: Masker | None,
    others: Mapping[str, OtherTable] | None = None,
) -> tuple[str, QueryResult]:
    """Check and run SQL from a model. With a masker, errors do not quote personal data."""
    if masker is None:
        return await asyncio.to_thread(check_and_run, candidate, columns, path, others or {})
    candidate = masker.restore_sql(candidate)
    safe = await asyncio.to_thread(validate_sql, candidate, columns, table_name=TABLE_NAME)
    try:
        return safe, await asyncio.to_thread(run_limited, safe, path)
    except QueryExecutionError as error:
        raise type(error)(masker.error(str(error), safe)) from None


def make_masker(dataset: Dataset, path: Path) -> Masker | None:
    if dataset.masked_columns is None:
        return None
    return Masker(dataset.masked_columns, read_column_types(path), dataset.profile)


def _run_code(code: str, path: Path) -> SandboxOutput:
    if not _sandbox_slots.acquire(timeout=QUEUE_TIMEOUT_SECONDS):
        raise ServerBusy
    try:
        return run_python(code, path)
    finally:
        _sandbox_slots.release()


def describe_failure(error: Exception, target: ResolvedProvider) -> tuple[str, str]:
    """A code and a message that is safe to show, for anything that can end an answer."""
    if isinstance(error, LLMError):
        diagnosis = diagnose(
            error,
            target.spec,
            model=target.model,
            timeout_seconds=target.config.timeout_seconds,
        )
        return diagnosis.code, diagnosis.message
    if isinstance(error, QuotaExceeded):
        return error.code, error.detail
    if isinstance(error, PythonGenerationError | SandboxError):
        return "python_error", str(error)
    if isinstance(error, SQLGenerationError):
        return "no_sql", f"{error}. Try rephrasing the question."
    if isinstance(error, DestructiveSQLError):
        return "refused", DESTRUCTIVE_REFUSAL
    if isinstance(error, SQLValidationError):
        return "invalid_sql", plain_message(error)
    if isinstance(error, QueryTimeoutError):
        return "query_timeout", f"{error}. Try asking about a shorter period or fewer columns."
    if isinstance(error, QueryMemoryError):
        return "query_memory", str(error)
    if isinstance(error, QueryExecutionError):
        logger.warning("Query failed", exc_info=error)
        return "query_failed", "The query could not be run"
    if isinstance(error, ServerBusy):
        return "busy", "The server is busy. Try again shortly."
    logger.error("Ask failed", exc_info=error)
    return "internal_error", "An internal error occurred"


@router.post(
    "/{dataset_id}/ask",
    response_class=StreamingResponse,
    dependencies=[Depends(counts_as_query)],
)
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

    others = choose_tables(db, user, dataset, body.also)
    question = body.question.strip()
    history: list[tuple[str, str]] = []
    conversation_id = body.conversation_id
    if conversation_id is not None:
        conversation = get_owned_conversation(db, conversation_id, user.id)
        if conversation is None or conversation.dataset_id != dataset_id:
            raise HTTPException(status_code=404, detail="Conversation not found")
        history = recent_turns(
            db, conversation_id, {name: str(table.id) for name, table in others.items()}
        )
    pending = pending_clarification(db, conversation_id) if conversation_id else None
    typed = question
    if pending:
        asked_about, asked = pending
        question = f"{asked_about}\nYou asked: {asked}\nAnswer: {typed}"[:MAX_QUESTION_CHARS]

    profile, descriptions = dataset.profile, dataset.column_descriptions
    title = dataset.name
    # What the checks after the model go by: the columns of every table in the question.
    known = merge_profiles(profile, [t.profile for t in others.values()]) if others else profile
    metrics = metrics_for(db, user.id, dataset, read_column_types(path))
    if conversation_id is None:
        conversation_id = create_conversation(
            db, owner_id=user.id, dataset_id=dataset_id, title=question
        )
    saved_id = conversation_id
    add_message(db, saved_id, role="user", content=typed)

    keys = [target.config.api_key for target in targets]
    trace = Trace(tuple(key.get_secret_value() for key in keys if key))
    clients = [
        RecordingClient(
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
    masker = make_masker(dataset, path)
    # Saved examples can name people from any dataset, so they are left out of masked questions.
    learned = [] if masker else own_examples(db, user.id)
    tiers = []
    for client, target in zip(clients, targets, strict=True):
        strategy = choose_strategy(target.spec, target.model)
        strategy = strategy.model_copy(
            update={"own_examples": learned, "several_tables": bool(others)}
        )
        config = strategy.apply_to(target.config)
        sender = MaskingClient(cast(LLMClient, client), masker) if masker else client
        tiers.append(Tier(cast(LLMClient, sender), config, strategy))

    def restore(text: str) -> str:
        return masker.restore(text) if masker else text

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

    # Ends the read, which gives the connection back. Models can take minutes to answer.
    db.commit()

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
                key: trace.clean(restore(value)) if isinstance(value, str) else value
                for key, value in attempt.model_dump().items()
            }
            for attempt in attempts
        ]

    def tables_in(sql: str) -> dict[str, str]:
        """The other tables a query reads, which it needs to run again."""
        return {name: str(others[name].id) for name in sorted(used_tables(sql, others))}

    def fail(code: str, message: str, sql: str | None = None) -> str:
        sql = sql or (attempts[-1].sql if attempts else None)
        sql = masker.restore_sql(sql) if masker and sql else sql
        # A query that failed may not even parse, so it keeps every table it could have meant.
        tables = {name: str(table.id) for name, table in others.items()} if sql else {}
        save(message, sql, {"error": code, "attempts": tried(), "tables": tables})
        return sse_event("error", {"code": code, "message": message, "sql": sql, "tables": tables})

    def done() -> str:
        message_id = str(reply_id) if reply_id else None
        return sse_event("done", {**usage(), "message_id": message_id})

    def stage(name: str) -> str:
        trace.stage(name)
        return sse_event("stage", {"stage": name})

    async def events() -> AsyncIterator[str]:
        sql: str | None = None
        active = 0
        try:
            yield sse_event("conversation", {"id": str(saved_id)})
            if is_destructive_request(typed):
                save(DESTRUCTIVE_REFUSAL, None, {"from_model": False})
                yield sse_event("answer", {"text": DESTRUCTIVE_REFUSAL, "from_model": False})
                yield done()
                return
            yield stage("planning")
            if masker:
                asked = [question, *(past for past, _ in history)]
                await asyncio.to_thread(masker.learn, path, asked, [sql for _, sql in history])
            schema, columns, hidden = await asyncio.to_thread(
                schema_and_columns, path, profile, question, descriptions, metrics, masker
            )

            if others:
                schema, more = await asyncio.to_thread(
                    add_tables, schema, title, path, columns, others, question
                )
                hidden += more

            if hidden:
                logger.warning("Instruction-like values hidden", extra={"count": hidden})
                yield sse_event("warning", {"message": HIDDEN_VALUES_WARNING})

            # A follow-up can mean the measure of the question before it, so only a first one is
            # checked. Never ask twice in a row.
            vague = None
            if pending is None and not history and known:
                vague = find_vague(question, known, metrics)
            if vague:
                save(
                    vague.question,
                    None,
                    {
                        "clarification": True,
                        "full_question": question,
                        "from_model": False,
                        "follow_ups": vague.options,
                    },
                )
                yield sse_event(
                    "answer",
                    {
                        "text": vague.question,
                        "from_model": False,
                        "follow_ups": vague.options,
                    },
                )
                yield done()
                return

            purpose("routing")
            route = await choose_route(
                tiers[0].client,
                tiers[0].config,
                schema_text=schema,
                question=question,
                history=history,
                # The sandbox gets one file, so questions over several tables are always SQL.
                allow_python=settings.python_analysis_enabled and not others,
                allow_clarify=pending is None,  # Never ask twice in a row.
                several_tables=bool(others),
            )
            if route.kind == "clarify":
                asking = restore(route.question)
                save(asking, None, {"clarification": True, "full_question": question})
                yield sse_event("answer", {"text": asking, "from_model": True})
                yield done()
                return

            if route.kind == "python":
                sandbox_seconds.check(user.id, settings.sandbox_minutes_per_day * 60)
                purpose("python_generation")
                yield stage("writing_code")
                code = await generate_python(
                    tiers[0].client, tiers[0].config, schema_text=schema, question=question
                )
                code = masker.restore_code(code) if masker else code
                yield sse_event("code", {"code": code})
                yield stage("running")
                started = time.monotonic()
                try:
                    output = await asyncio.to_thread(_run_code, code, path)
                finally:
                    sandbox_seconds.add(user.id, time.monotonic() - started)
                if output.error:
                    save(output.error, None, {"error": "python_error", "code": code})
                    yield sse_event("error", {"code": "python_error", "message": output.error})
                    return
                python = output.model_dump()
                for table in python["tables"]:
                    table["rows"] = table["rows"][:MAX_SAVED_ROWS]
                text = "\n".join(output.texts) or "The results are shown below."
                yield sse_event("python", python)
                save(text, None, {"code": code, "python": python, "usage": usage()})
                yield sse_event("answer", {"text": text, "from_model": True})
                yield done()
                return

            purpose("sql_generation")
            yield stage("writing_sql")

            async def execute(candidate: str) -> tuple[str, QueryResult]:
                return await execute_sql(candidate, columns, path, masker, others)

            outcome = Outcome()
            async for step in answer_in_tiers(
                tiers,
                schema_text=schema,
                question=question,
                history=history,
                execute=execute,
                attempts=attempts,
                hidden=[
                    text
                    for file in (path, *(table.path for table in others.values()))
                    for text in (str(file.resolve()), str(file))
                ],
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
                refusal = restore(outcome.refusal or "")
                save(refusal, None, {"from_model": True, "attempts": tried()})
                yield sse_event("answer", {"text": refusal, "from_model": True})
                yield done()
                return
            sql, result = outcome.sql, outcome.result
            tables = tables_in(sql)
            yield sse_event("sql", {"sql": sql, "tables": tables})

            yield sse_event("result", result.model_dump())
            chart = visualize(result).model_dump()
            yield sse_event("chart", chart)
            assumptions = [
                item.model_dump()
                for item in describe_assumptions(sql, known, returned_rows=len(result.rows))
            ]
            yield sse_event("assumptions", {"items": assumptions})

            yield stage("explaining")
            purpose("explanation")
            try:
                answer = await explain_result(
                    tiers[active].client,
                    tiers[active].config,
                    question=question,
                    sql=sql,
                    # All rows are masked, because the facts about the result use all of them.
                    result=masker.result(result, sql, len(result.rows)) if masker else result,
                    columns=list(columns),
                )
            except LLMCancelledError:
                raise
            except LLMError as exc:
                # The figures are known by now, so they are kept and summed up without a model.
                _, message = describe_failure(exc, targets[active])
                yield sse_event("warning", {"message": f"{message} {PLAIN_SUMMARY}"})
                answer = summarize(result, sql)
            answer.text = restore(answer.text)
            follow_ups = [restore(item) for item in answer.follow_ups]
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
                    "follow_ups": follow_ups,
                    "usage": usage(),
                    "attempts": tried(),
                    "model": targets[active].model,
                    "tables": tables,
                },
            )
            yield sse_event(
                "answer",
                {"text": answer.text, "from_model": answer.from_model, "follow_ups": follow_ups},
            )
            yield done()
        except LLMCancelledError:
            return
        except Exception as exc:  # noqa: BLE001 (logged in describe_failure)
            yield fail(*describe_failure(exc, targets[active]), sql)

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post(
    "/{dataset_id}/query",
    response_model=QueryResponse,
    dependencies=[Depends(counts_as_query)],
)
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
        others = load_tables(db, user, body.tables or {})
        sql, result = check_and_run(body.sql, read_column_types(path), path, others)
    except SQLValidationError as exc:
        raise HTTPException(status_code=422, detail=plain_message(exc)) from None
    except (QueryTimeoutError, QueryMemoryError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from None
    except QueryExecutionError:
        raise HTTPException(status_code=422, detail="The query could not be run") from None
    except ServerBusy:
        raise HTTPException(status_code=503, detail="The server is busy") from None
    return QueryResponse(
        sql=sql,
        result=result,
        chart=visualize(result),
        assumptions=describe_assumptions(
            sql,
            (
                merge_profiles(dataset.profile, [table.profile for table in others.values()])
                if others
                else dataset.profile
            ),
            returned_rows=len(result.rows),
        ),
    )
