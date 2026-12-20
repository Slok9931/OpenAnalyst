import math
from collections.abc import Sequence

import litellm

from app.llm.types import Message, Usage

CHARS_PER_TOKEN = 4
MESSAGE_OVERHEAD_TOKENS = 4
REPLY_PRIMING_TOKENS = 3


def count_text_tokens(text: str) -> int:
    if not text:
        return 0
    try:
        return len(litellm.encoding.encode(text, disallowed_special=()))
    except (AttributeError, OSError, RuntimeError, TypeError, ValueError):
        return max(1, math.ceil(len(text) / CHARS_PER_TOKEN))


def estimate_usage(messages: Sequence[Message], completion_text: str) -> Usage:
    prompt_tokens = REPLY_PRIMING_TOKENS + sum(
        MESSAGE_OVERHEAD_TOKENS + count_text_tokens(message.content) for message in messages
    )
    completion_tokens = count_text_tokens(completion_text)
    return Usage(
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_tokens=prompt_tokens + completion_tokens,
        estimated=True,
    )
