"""Ask a question about a dataset. The answer is streamed as server-sent events.

Events, in order: `stage` (planning, writing_sql, running, explaining), `sql`, `result`,
`chart`, `answer`, `done`. A failure ends the stream with `error` instead of `done`.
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
from app.data.dataset_checks import build_profile_with_checks
from app.data.query_runner import (
    QueryExecutionError,
    QueryMemoryError,
    QueryResult,
    QueryTimeoutError,
    read_column_types,
    run_query,
)
from app.data.schema_summary import build_schema_text
from app.data.sql_validator import SQLValidationError, validate_sql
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
from app.llm.resolver import ResolvedProvider, resolve_llm_target
from app.llm.text_to_sql import TABLE_NAME, SQLGenerationError, generate_sql
from app.llm.types import CompletionRequest, CompletionResponse, Usage
from app.llm.usage import estimate_cost
from app.models import Dataset
from app.schemas.ask import AskRequest

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/datasets", tags=["ask"])

MAX_RUNNING_QUERIES = 4
QUEUE_TIMEOUT_SECONDS = 10.0
_query_slots = threading.BoundedSemaphore(MAX_RUNNING_QUERIES)


class _ServerBusy(Exception):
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
        is_disconnected: Callable[[], Awaitable[bool]],
    ) -> None:
        self.client = client
        self.target = target
        self.db = db
        self.owner_id = owner_id
        self.catalog = catalog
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
            raise
        self._record(response.usage, started)
        return response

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
                usage=usage,
                cost=cost,
                latency_ms=round((time.perf_counter() - started) * 1000),
                status="success" if error_code is None else "error",
                error_code=error_code,
            )
        except SQLAlchemyError:
            self.db.rollback()
            logger.warning("Could not record usage", extra={"purpose": self.purpose})

    def summary(self) -> dict[str, Any]:
        known = [cost for cost in self.costs if cost is not None]
        # The cost is unknown if it is unknown for any call.
        cost_usd = sum(known) if len(known) == len(self.costs) else None
        return {"total_tokens": self.total_tokens, "cost_usd": cost_usd}


def _event(name: str, data: dict[str, Any]) -> str:
    return f"event: {name}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"


def _schema_and_columns(
    path: Path,
    profile: dict[str, Any] | None,
    question: str,
    descriptions: dict[str, str] | None,
    metrics: dict[str, str] | None,
) -> tuple[str, dict[str, str]]:
    profile = profile or build_profile_with_checks(path)
    if profile is None:
        raise QueryExecutionError("The dataset could not be profiled")
    schema = build_schema_text(
        profile,
        table_name=TABLE_NAME,
        question=question,
        column_descriptions=descriptions,
        metrics=metrics,
    )
    return schema, read_column_types(path)


def _run(sql: str, path: Path) -> QueryResult:
    if not _query_slots.acquire(timeout=QUEUE_TIMEOUT_SECONDS):
        raise _ServerBusy
    try:
        return run_query(sql, path, table_name=TABLE_NAME)
    finally:
        _query_slots.release()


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
    # Problems found here get a normal HTTP status, before the stream starts.
    dataset = db.get(Dataset, dataset_id)
    if dataset is None or dataset.owner_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dataset not found")
    path = Path(dataset.storage_path)
    if not path.exists():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dataset file not found")
    try:
        target = resolve_llm_target(
            body.provider,
            db=db,
            owner_id=user.id,
            key_storage_mode=settings.key_storage_mode,
            encryptor=encryptor,
        )
    except LLMConfigurationNotFoundError as exc:
        raise HTTPException(status_code=404, detail=exc.message) from None
    except LLMConfigurationError as exc:
        raise HTTPException(status_code=422, detail=exc.message) from None

    profile, descriptions, metrics = dataset.profile, dataset.column_descriptions, dataset.metrics
    client = _RecordingClient(
        llm,
        target,
        db=db,
        owner_id=user.id,
        catalog=catalog,
        is_disconnected=http_request.is_disconnected,
    )
    model_client = cast(LLMClient, client)  # Both steps only call `complete`.
    question = body.question.strip()

    async def events() -> AsyncIterator[str]:
        sql: str | None = None
        try:
            yield _event("stage", {"stage": "planning"})
            schema, columns = await asyncio.to_thread(
                _schema_and_columns, path, profile, question, descriptions, metrics
            )

            yield _event("stage", {"stage": "writing_sql"})
            generation = await generate_sql(
                model_client, target.config, schema_text=schema, question=question
            )
            if generation.sql is None:
                yield _event("answer", {"text": generation.refusal, "from_model": True})
                yield _event("done", client.summary())
                return
            sql = generation.sql
            sql = await asyncio.to_thread(validate_sql, sql, columns, table_name=TABLE_NAME)
            yield _event("sql", {"sql": sql})

            yield _event("stage", {"stage": "running"})
            result = await asyncio.to_thread(_run, sql, path)
            yield _event("result", result.model_dump())
            yield _event("chart", visualize(result).model_dump())

            yield _event("stage", {"stage": "explaining"})
            client.purpose = "explanation"
            answer = await explain_result(
                model_client, target.config, question=question, sql=sql, result=result
            )
            yield _event("answer", {"text": answer.text, "from_model": answer.from_model})
            yield _event("done", client.summary())
        except LLMCancelledError:
            return
        except LLMError as exc:
            diagnosis = diagnose(
                exc,
                target.spec,
                model=target.model,
                timeout_seconds=target.config.timeout_seconds,
            )
            yield _error(diagnosis.code, diagnosis.message)
        except SQLGenerationError as exc:
            yield _error("no_sql", f"{exc}. Try rephrasing the question.")
        except SQLValidationError as exc:
            yield _error("invalid_sql", str(exc), sql)
        except QueryTimeoutError as exc:
            yield _error("query_timeout", str(exc), sql)
        except QueryMemoryError as exc:
            yield _error("query_memory", str(exc), sql)
        except QueryExecutionError:
            # The database message can name server paths, so it is not sent.
            logger.warning("Query failed", exc_info=True)
            yield _error("query_failed", "The query could not be run", sql)
        except _ServerBusy:
            yield _error("busy", "The server is busy. Try again shortly.", sql)
        except Exception:
            logger.exception("Ask failed")
            yield _error("internal_error", "An internal error occurred")

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _error(code: str, message: str, sql: str | None = None) -> str:
    return _event("error", {"code": code, "message": message, "sql": sql})
