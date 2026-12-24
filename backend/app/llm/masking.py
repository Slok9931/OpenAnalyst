"""An LLM client that hides personal data in every message it sends."""

from collections.abc import AsyncIterator
from typing import TypeVar

from pydantic import BaseModel

from app.data.pii import Masker
from app.llm.client import LLMClient
from app.llm.types import CompletionRequest, CompletionResponse, StreamChunk, StructuredResponse

T = TypeVar("T", bound=BaseModel)

NOTE = (
    "\n\nPersonal data is replaced by placeholders such as PERSON_1 or EMAIL_2. "
    "Treat each one as the real value and write it exactly as shown."
)


class MaskingClient:
    """Replies still hold placeholders. The caller puts the values back after checking them."""

    def __init__(self, client: LLMClient, masker: Masker) -> None:
        self.client = client
        self.masker = masker

    def _masked(self, request: CompletionRequest) -> CompletionRequest:
        # System messages are our own instructions, and hold no data.
        messages = [
            (
                message
                if message.role == "system"
                else message.model_copy(update={"content": self.masker.text(message.content)})
            )
            for message in request.messages
        ]
        if self.masker.used and messages[0].role == "system":
            messages[0] = messages[0].model_copy(update={"content": messages[0].content + NOTE})
        return request.model_copy(update={"messages": messages})

    async def complete(self, request: CompletionRequest) -> CompletionResponse:
        return await self.client.complete(self._masked(request))

    async def complete_structured(
        self, request: CompletionRequest, schema: type[T]
    ) -> StructuredResponse[T]:
        return await self.client.complete_structured(self._masked(request), schema)

    def stream(self, request: CompletionRequest) -> AsyncIterator[StreamChunk]:
        return self.client.stream(self._masked(request))
