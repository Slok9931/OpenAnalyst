"""An LLM client that records the tokens, cost and time of every call."""

import logging
import time
from collections.abc import Awaitable, Callable
from uuid import UUID

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.llm.call_log import record_llm_call
from app.llm.cancellation import run_cancellable
from app.llm.capabilities import ModelCatalog
from app.llm.client import LLMClient
from app.llm.errors import LLMCancelledError, LLMError
from app.llm.resolver import ResolvedProvider
from app.llm.trace import Trace
from app.llm.types import CompletionRequest, CompletionResponse, Usage
from app.llm.usage import estimate_cost

logger = logging.getLogger(__name__)


class RecordingClient:
    """Cancel model calls when the browser leaves, and record the usage of each one."""

    def __init__(
        self,
        client: LLMClient,
        target: ResolvedProvider,
        *,
        db: Session,
        owner_id: UUID,
        catalog: ModelCatalog,
        conversation_id: UUID | None = None,
        trace: Trace | None = None,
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
        if self.trace is None:
            return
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
