"""Ask several models the same question, side by side.

Each model writes and runs its own SQL. Events, as server-sent events: `stage` and `outcome` hold
the `index` of the model, in the order of the request. `agreement` comes last, and groups the
models whose queries returned the same rows. Nothing is saved except the usage of each call.
"""

import asyncio
import contextlib
import time
from collections.abc import AsyncIterator
from typing import Any, cast
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse

from app.api.v1.ask import (
    MAX_SAVED_ROWS,
    describe_failure,
    execute_sql,
    make_masker,
    schema_and_columns,
    sse_event,
)
from app.api.v1.datasets import owned_dataset_file
from app.api.v1.limits import can_compare, counts_as_query
from app.api.v1.providers import (
    LLM,
    AppSettings,
    AuthenticatedUser,
    Catalog,
    DatabaseSession,
    OptionalEncryptor,
)
from app.data.feedback import own_examples
from app.data.metrics import metrics_for
from app.data.query_runner import QueryResult, read_column_types
from app.data.visualization import visualize
from app.llm.client import LLMClient
from app.llm.errors import LLMConfigurationError, LLMConfigurationNotFoundError
from app.llm.guardrails import DESTRUCTIVE_REFUSAL, is_destructive_request
from app.llm.masking import MaskingClient
from app.llm.recording import RecordingClient
from app.llm.repair import Outcome, result_key, write_and_run
from app.llm.resolver import ResolvedProvider, resolve_llm_target
from app.llm.strategy import choose_strategy
from app.schemas.ask import CompareRequest

router = APIRouter(prefix="/datasets", tags=["ask"])


@router.post(
    "/{dataset_id}/compare",
    response_class=StreamingResponse,
    dependencies=[Depends(can_compare), Depends(counts_as_query)],
)
async def compare_models(
    dataset_id: UUID,
    body: CompareRequest,
    http_request: Request,
    db: DatabaseSession,
    user: AuthenticatedUser,
    settings: AppSettings,
    encryptor: OptionalEncryptor,
    llm: LLM,
    catalog: Catalog,
) -> StreamingResponse:
    dataset, path = owned_dataset_file(db, dataset_id, user)
    question = body.question.strip()
    if is_destructive_request(question):
        raise HTTPException(422, detail=DESTRUCTIVE_REFUSAL)
    try:
        targets = [
            resolve_llm_target(
                selection,
                db=db,
                owner_id=user.id,
                key_storage_mode=settings.key_storage_mode,
                encryptor=encryptor,
            )
            for selection in body.providers
        ]
    except LLMConfigurationNotFoundError as error:
        raise HTTPException(404, detail=error.message) from None
    except LLMConfigurationError as error:
        raise HTTPException(422, detail=error.message) from None

    profile, descriptions = dataset.profile, dataset.column_descriptions
    metrics = metrics_for(db, user.id, dataset, read_column_types(path))
    learned = [] if dataset.masked_columns is not None else own_examples(db, user.id)
    db.commit()  # Gives the connection back while the models work.
    # Two local models at once compete for the same memory, so they take turns.
    local_turn = asyncio.Lock()
    queue: asyncio.Queue[tuple[str, dict[str, Any]]] = asyncio.Queue()
    keys: dict[int, str] = {}

    async def run(index: int, target: ResolvedProvider) -> None:
        def send(name: str, **data: Any) -> None:
            queue.put_nowait((name, {"index": index, **data}))

        client = RecordingClient(
            llm,
            target,
            db=db,
            owner_id=user.id,
            catalog=catalog,
            is_disconnected=http_request.is_disconnected,
        )
        client.purpose = "comparison"
        strategy = choose_strategy(target.spec, target.model)
        strategy = strategy.model_copy(update={"own_examples": learned})
        masker = make_masker(dataset, path)
        sender = MaskingClient(cast(LLMClient, client), masker) if masker else client
        outcome, error = Outcome(), None
        send("stage", stage="waiting")
        async with local_turn if target.spec.runs_locally else contextlib.nullcontext():
            started = time.perf_counter()
            try:
                if masker:
                    await asyncio.to_thread(masker.learn, path, [question])
                schema, columns, _ = await asyncio.to_thread(
                    schema_and_columns, path, profile, question, descriptions, metrics, masker
                )

                async def execute(candidate: str) -> tuple[str, QueryResult]:
                    return await execute_sql(candidate, columns, path, masker)

                send("stage", stage="writing_sql")
                async for step in write_and_run(
                    cast(LLMClient, sender),
                    strategy.apply_to(target.config),
                    schema_text=schema,
                    question=question,
                    history=[],
                    execute=execute,
                    attempts=[],
                    hidden=(str(path.resolve()), str(path)),
                    strategy=strategy,
                    columns=columns,
                ):
                    if isinstance(step, Outcome):
                        outcome = step
                    else:
                        send("stage", stage=step)
            except Exception as failure:  # noqa: BLE001 (logged in describe_failure)
                error = describe_failure(failure, target)[1]
            latency = round((time.perf_counter() - started) * 1000)

        result = outcome.result
        if result is not None:
            keys[index] = result_key(result)
        costs = [cost for cost in client.costs if cost is not None]
        send(
            "outcome",
            model=target.model,
            sql=outcome.sql,
            result=(
                {**result.model_dump(), "rows": result.rows[:MAX_SAVED_ROWS]} if result else None
            ),
            row_count=len(result.rows) if result else 0,
            chart=visualize(result).model_dump() if result else None,
            refusal=(
                masker.restore(outcome.refusal) if masker and outcome.refusal else outcome.refusal
            ),
            error=error,
            latency_ms=latency,
            total_tokens=client.total_tokens,
            cost_usd=sum(costs) if len(costs) == len(client.costs) else None,
        )

    async def events() -> AsyncIterator[str]:
        tasks = [asyncio.create_task(run(index, target)) for index, target in enumerate(targets)]
        try:
            waiting = len(tasks)
            while waiting:
                name, data = await queue.get()
                waiting -= name == "outcome"
                yield sse_event(name, data)
            groups: dict[str, list[int]] = {}
            for index in sorted(keys):
                groups.setdefault(keys[index], []).append(index)
            yield sse_event("agreement", {"groups": list(groups.values())})
        finally:  # The browser left, or everything is done.
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
