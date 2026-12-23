"""Shared parts of reading a model's reply."""

import re
from typing import TypeVar

from pydantic import BaseModel, ValidationError

TABLE_NAME = "dataset"

T = TypeVar("T", bound=BaseModel)

_THINKING = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)


class SQLGenerationError(Exception):
    """The model replied, but not with a usable query."""

    def __init__(self, message: str, reply: str = "") -> None:
        super().__init__(message)
        self.reply = reply


def strip_thinking(content: str) -> str:
    return _THINKING.sub("", content)


def parse_json(content: str, schema: type[T]) -> T:
    """Read a constrained reply. Servers that ignore the constraint may wrap it in prose."""
    text = strip_thinking(content)
    start, end = text.find("{"), text.rfind("}")
    try:
        return schema.model_validate_json(text[start : end + 1])
    except ValidationError as exc:
        problem = exc.errors(include_url=False, include_input=False)[0]
        where = ".".join(str(part) for part in problem["loc"]) or "reply"
        raise SQLGenerationError(f"The reply is not valid: {where}: {problem['msg']}") from None
