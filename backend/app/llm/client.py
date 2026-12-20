from collections.abc import AsyncIterator
from typing import Protocol, TypeVar

from pydantic import BaseModel

from app.llm.types import CompletionRequest, CompletionResponse, StreamChunk, StructuredResponse

T = TypeVar("T", bound=BaseModel)


class LLMClient(Protocol):
    async def complete(self, request: CompletionRequest) -> CompletionResponse: ...

    async def complete_structured(
        self, request: CompletionRequest, schema: type[T]
    ) -> StructuredResponse[T]: ...

    def stream(self, request: CompletionRequest) -> AsyncIterator[StreamChunk]: ...
