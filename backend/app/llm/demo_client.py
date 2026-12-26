"""Answers for the provider "demo", worked out here by simple rules. It is not a model."""

from collections.abc import AsyncIterator
from typing import TypeVar

from pydantic import BaseModel

from app.llm.client import LLMClient
from app.llm.errors import LLMInvalidRequestError
from app.llm.types import (
    CompletionRequest,
    CompletionResponse,
    StreamChunk,
    StructuredResponse,
    Usage,
)

T = TypeVar("T", bound=BaseModel)
PREFIX = "demo/"


def _answer(request: CompletionRequest) -> CompletionResponse:
    from demo.model import reply

    model = request.config.model.removeprefix(PREFIX)
    text = reply([message.model_dump() for message in request.messages], model)
    sent = sum(len(message.content) for message in request.messages) // 4
    got = len(text) // 4 + 1
    usage = Usage(
        prompt_tokens=sent, completion_tokens=got, total_tokens=sent + got, estimated=True
    )
    return CompletionResponse(content=text, model=model, finish_reason="stop", usage=usage)


class DemoLLMClient:
    """Passes everything for a real provider on."""

    def __init__(self, inner: LLMClient) -> None:
        self._inner = inner

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        if request.config.model.startswith(PREFIX):
            return _answer(request)
        return await self._inner.complete(request)

    async def complete_structured(
        self, request: CompletionRequest, schema: type[T]
    ) -> StructuredResponse[T]:
        if request.config.model.startswith(PREFIX):
            raise LLMInvalidRequestError("The demo model only writes text")
        return await self._inner.complete_structured(request, schema)

    async def stream(self, request: CompletionRequest) -> AsyncIterator[StreamChunk]:
        if request.config.model.startswith(PREFIX):
            response = _answer(request)
            yield StreamChunk(delta=response.content, finish_reason="stop", usage=response.usage)
            return
        async for chunk in self._inner.stream(request):
            yield chunk
