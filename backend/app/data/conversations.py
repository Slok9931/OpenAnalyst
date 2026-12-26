"""Store conversations and read back the turns a follow-up question needs."""

from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Conversation, Message

MAX_HISTORY_TURNS = 3
MAX_TITLE_CHARS = 80


def create_conversation(db: Session, *, owner_id: UUID, dataset_id: UUID, title: str) -> UUID:
    title = " ".join(title.split())[:MAX_TITLE_CHARS]
    conversation = Conversation(owner_id=owner_id, dataset_id=dataset_id, title=title)
    db.add(conversation)
    db.commit()
    return conversation.id


def get_owned_conversation(
    db: Session, conversation_id: UUID, owner_id: UUID
) -> Conversation | None:
    conversation = db.get(Conversation, conversation_id)
    if conversation is None or conversation.owner_id != owner_id:
        return None
    return conversation


def add_message(
    db: Session,
    conversation_id: UUID,
    *,
    role: str,
    content: str,
    sql: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> UUID:
    now = datetime.now(UTC)
    message = Message(
        conversation_id=conversation_id,
        role=role,
        content=content,
        sql_query=sql,
        result_metadata=metadata,
        created_at=now,
    )
    db.add(message)
    conversation = db.get(Conversation, conversation_id)
    if conversation is not None:
        conversation.updated_at = now
    db.commit()
    return message.id


def recent_turns(
    db: Session, conversation_id: UUID, tables: Mapping[str, str] | None = None
) -> list[tuple[str, str]]:
    """The last questions that were answered with SQL, oldest first, as (question, sql).

    A query over other datasets is left out once they are no longer among `tables`.
    """
    messages = db.scalars(
        select(Message)
        .where(Message.conversation_id == conversation_id)
        .order_by(Message.created_at)
    ).all()
    turns: list[tuple[str, str]] = []
    question: str | None = None
    for message in messages:
        if message.role == "user":
            question = message.content
            continue
        # After a clarification, the reply carries the whole question.
        question = (message.result_metadata or {}).get("full_question", question)
        failed = (message.result_metadata or {}).get("error")
        needs = (message.result_metadata or {}).get("tables") or {}
        available = needs.items() <= (tables or {}).items()
        if question is not None and message.sql_query and not failed and available:
            turns.append((question, message.sql_query))
        question = None
    return turns[-MAX_HISTORY_TURNS:]


def pending_clarification(db: Session, conversation_id: UUID) -> tuple[str, str] | None:
    """(question, what was asked), if the last reply asked the user to clarify."""
    last = db.scalars(
        select(Message)
        .where(Message.conversation_id == conversation_id, Message.role == "assistant")
        .order_by(Message.created_at.desc())
        .limit(1)
    ).first()
    metadata = (last.result_metadata or {}) if last else {}
    if last is None or not metadata.get("clarification"):
        return None
    return str(metadata.get("full_question", "")), last.content
