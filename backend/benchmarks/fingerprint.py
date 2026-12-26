"""Identify the prompts, so a test can tell whether they changed since the last benchmark."""

import hashlib
import json
from pathlib import Path

from app.llm import planner, query_spec, router, text_to_sql, vague
from app.llm.examples import LIBRARY_PATH
from app.llm.strategy import Strategy

RESULTS_PATH = Path(__file__).resolve().parent / "results.json"


def prompt_fingerprint() -> str:
    """Only what can change a score. The explanation is written after the rows are judged."""
    strategy = Strategy(list_columns=True)
    messages = text_to_sql.build_messages("schema", "question", (), strategy, ["column"])
    parts = [
        *(message.content for message in messages),
        text_to_sql.STRUCTURED_PROMPT,
        text_to_sql.for_several_tables(text_to_sql.SYSTEM_PROMPT),
        query_spec.SPEC_PROMPT,
        json.dumps(query_spec.QuerySpec.model_json_schema(), sort_keys=True),
        planner.PLAN_PROMPT,
        *router.OPTIONS,
        Path(vague.__file__).read_text(encoding="utf-8"),  # Its rules decide what is asked.
        LIBRARY_PATH.read_text(encoding="utf-8"),
    ]
    return hashlib.sha256("\x00".join(parts).encode()).hexdigest()[:16]


if __name__ == "__main__":
    print(prompt_fingerprint())
