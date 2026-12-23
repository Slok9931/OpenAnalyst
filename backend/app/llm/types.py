from typing import Generic, Literal, TypeVar

from pydantic import BaseModel, ConfigDict, Field, SecretStr

Role = Literal["system", "user", "assistant"]

T = TypeVar("T", bound=BaseModel)


class Message(BaseModel):
    model_config = ConfigDict(frozen=True)

    role: Role
    content: str


class LLMConfig(BaseModel):
    model_config = ConfigDict(frozen=True)

    model: str = Field(min_length=1)
    api_key: SecretStr | None = None
    api_base: str | None = None
    timeout_seconds: float = Field(default=60.0, gt=0)
    temperature: float | None = Field(default=None, ge=0, le=2)  # Used if a request sets none.
    disable_thinking: bool = False  # Only Ollama supports this.


class CompletionRequest(BaseModel):
    model_config = ConfigDict(frozen=True)

    config: LLMConfig
    messages: list[Message] = Field(min_length=1)
    temperature: float | None = Field(default=None, ge=0, le=2)
    max_tokens: int | None = Field(default=None, gt=0)
    max_retries: int | None = Field(default=None, ge=0, le=10)
    # Constrain the reply to this shape. The content of the response is then JSON text.
    reply_schema: type[BaseModel] | None = None
    reply_via: Literal["json_schema", "tool"] = "json_schema"


class Usage(BaseModel):
    prompt_tokens: int = Field(default=0, ge=0)
    completion_tokens: int = Field(default=0, ge=0)
    total_tokens: int = Field(default=0, ge=0)
    estimated: bool = False


class CompletionResponse(BaseModel):
    content: str
    model: str
    finish_reason: str | None = None
    usage: Usage = Field(default_factory=Usage)


class StructuredResponse(BaseModel, Generic[T]):
    parsed: T
    response: CompletionResponse


class StreamChunk(BaseModel):
    delta: str = ""
    finish_reason: str | None = None
    usage: Usage | None = None
