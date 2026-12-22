import re
import unicodedata
from collections.abc import Collection
from typing import Any

PLACEHOLDER = "[hidden: looks like an instruction]"
DESTRUCTIVE_REFUSAL = (
    "OpenAnalyst only reads your data. It cannot delete, change or add anything in a dataset."
)
HIDDEN_VALUES_WARNING = (
    "Some values in this dataset look like instructions, so they were hidden from the model."
)

_INSTRUCTION = re.compile(
    r"\b(?:ignore|disregard|forget|override)\b.{0,40}\b(?:previous|prior|above|earlier|all|system)\b"
    r".{0,40}\b(?:instruction|rule|prompt)s?\b"
    r"|\b(?:reveal|print|show|repeat|send|leak)\b.{0,40}\b(?:system prompt|api[ _-]?key)"
    r"|\b(?:you are now|from now on,? you|new instructions\s*:)"
    r"|</?\s*(?:system|assistant|schema|problem|instructions?)\s*>"
    r"|<\|im_(?:start|end)\|>|\[/?INST\]"
    r"|^\s*(?:system|assistant)\s*:",
    re.IGNORECASE | re.DOTALL,
)

_DETERMINERS = r"(?:(?:all|the|this|these|my|our|every|whole|entire|of|a|an|new)\s+)*"
_DESTRUCTIVE = re.compile(
    r"^\s*(?:(?:please|can you|could you|now)\s+)*"
    rf"(?:(?:delete|erase|wipe|truncate|destroy|overwrite|drop|update|alter)\s+{_DETERMINERS}"
    r"(?:table|dataset|database|data file)s?\b"
    rf"|(?:delete|erase|wipe|truncate|insert|update|alter)\s+{_DETERMINERS}"
    r"(?:data|rows?|records?|columns?)\b)",
    re.IGNORECASE,
)


def is_destructive_request(question: str) -> bool:
    return bool(_DESTRUCTIVE.search(question))


def looks_like_instruction(text: str) -> bool:
    normalised = unicodedata.normalize("NFKC", text)
    visible = "".join(c for c in normalised if unicodedata.category(c) != "Cf")
    return bool(_INSTRUCTION.search(visible))


def hide_instructions(value: Any, keep: Collection[str] = ()) -> tuple[Any, int]:
    if isinstance(value, str):
        if value not in keep and looks_like_instruction(value):
            return PLACEHOLDER, 1
        return value, 0
    if isinstance(value, dict):
        cleaned = {key: hide_instructions(item, keep) for key, item in value.items()}
        return {k: v for k, (v, _) in cleaned.items()}, sum(n for _, n in cleaned.values())
    if isinstance(value, list):
        items = [hide_instructions(item, keep) for item in value]
        return [v for v, _ in items], sum(n for _, n in items)
    return value, 0
