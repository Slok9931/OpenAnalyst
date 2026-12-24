"""Save ratings, and turn the ones the user agreed to share into examples for later prompts.

Examples are only ever used for the person who gave them.
"""

from uuid import UUID

import sqlglot
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session
from sqlglot import exp

from app.llm.examples import Example
from app.models import Feedback, Message

MAX_OWN_EXAMPLES = 200
MAX_EXAMPLE_COLUMNS = 12


def question_of(message: Message) -> str | None:
    """The question an answer replied to, including any clarification."""
    full = (message.result_metadata or {}).get("full_question")
    if full:
        return str(full)
    question = None
    for other in message.conversation.messages:
        if other.id == message.id:
            return question
        if other.role == "user":
            question = other.content
    return None


def make_example(question: str, sql: str, columns: dict[str, str]) -> Example:
    """Keep only the columns the query uses, so the prompt stays short."""
    tree = sqlglot.parse_one(sql, read="duckdb")
    used = {column.name.lower() for column in tree.find_all(exp.Column)}
    kept = {name: dtype for name, dtype in columns.items() if name.lower() in used}
    return Example(
        columns=dict(list(kept.items())[:MAX_EXAMPLE_COLUMNS]), question=question, sql=sql
    )


def own_examples(db: Session, owner_id: UUID) -> tuple[Example, ...]:
    rows = db.scalars(
        select(Feedback)
        .where(Feedback.owner_id == owner_id, Feedback.use_as_example.is_(True))
        .order_by(Feedback.updated_at.desc())
        .limit(MAX_OWN_EXAMPLES)
    )
    found = []
    for row in rows:
        try:
            found.append(Example.model_validate(row.example))
        except ValidationError:
            continue
    return tuple(found)
