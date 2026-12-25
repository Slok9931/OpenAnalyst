from pathlib import Path
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Response, status
from fastapi.responses import HTMLResponse
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.v1.providers import AuthenticatedUser, DatabaseSession
from app.api.v1.tables import load_tables
from app.data.conversations import get_owned_conversation
from app.data.feedback import make_example, question_of
from app.data.query_runner import read_column_types
from app.data.sql_validator import SQLValidationError, validate_sql
from app.exports.files import attachment, safe_stem
from app.exports.notebook import build_cells, to_notebook, to_script
from app.exports.report import conversation_sections, to_html
from app.exports.steps import steps_from_messages
from app.llm.text_to_sql import TABLE_NAME
from app.models import Conversation, Dataset, Feedback, Message
from app.schemas.conversation import (
    ConversationDetail,
    ConversationItem,
    ConversationListResponse,
)
from app.schemas.feedback import FeedbackItem, FeedbackRequest

router = APIRouter(prefix="/conversations", tags=["conversations"])


def _owned(db: Session, conversation_id: UUID, owner_id: UUID) -> Conversation:
    conversation = get_owned_conversation(db, conversation_id, owner_id)
    if conversation is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Conversation not found")
    return conversation


@router.get("", response_model=ConversationListResponse)
def list_conversations(
    db: DatabaseSession,
    user: AuthenticatedUser,
    dataset_id: UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ConversationListResponse:
    conditions = [Conversation.owner_id == user.id]
    if dataset_id is not None:
        conditions.append(Conversation.dataset_id == dataset_id)
    total = db.scalar(select(func.count(Conversation.id)).where(*conditions)) or 0
    rows = db.scalars(
        select(Conversation)
        .where(*conditions)
        .order_by(Conversation.updated_at.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    return ConversationListResponse(
        items=[ConversationItem.model_validate(row) for row in rows], total=total
    )


@router.get("/{conversation_id}", response_model=ConversationDetail)
def get_conversation(
    conversation_id: UUID, db: DatabaseSession, user: AuthenticatedUser
) -> ConversationDetail:
    detail = ConversationDetail.model_validate(_owned(db, conversation_id, user.id))
    for message in detail.messages:
        if message.result_metadata:
            message.result_metadata = {
                k: v for k, v in message.result_metadata.items() if k != "trace"
            }
    return detail


@router.get("/{conversation_id}/messages/{message_id}/trace")
def get_trace(
    conversation_id: UUID, message_id: UUID, db: DatabaseSession, user: AuthenticatedUser
) -> dict[str, Any]:
    for message in _owned(db, conversation_id, user.id).messages:
        metadata = message.result_metadata or {}
        if message.id == message_id and "trace" in metadata:
            return {**metadata["trace"], "attempts": metadata.get("attempts", [])}
    raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Trace not found")


def _answer(db: Session, conversation_id: UUID, message_id: UUID, owner_id: UUID) -> Message:
    for message in _owned(db, conversation_id, owner_id).messages:
        if message.id == message_id and message.role == "assistant":
            return message
    raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Answer not found")


@router.put("/{conversation_id}/messages/{message_id}/feedback", response_model=FeedbackItem)
def rate_answer(
    conversation_id: UUID,
    message_id: UUID,
    body: FeedbackRequest,
    db: DatabaseSession,
    user: AuthenticatedUser,
) -> Feedback:
    """Rate an answer. A corrected or approved query becomes an example only with consent."""
    message = _answer(db, conversation_id, message_id, user.id)
    dataset = message.conversation.dataset
    correction = (body.correction or "").strip() or None
    sql = correction or (message.sql_query if body.rating == "up" else None)
    columns: dict[str, str] = {}
    if correction or body.use_as_example:
        if dataset is None or not Path(dataset.storage_path).exists():
            raise HTTPException(status.HTTP_409_CONFLICT, detail="The dataset no longer exists")
        columns = read_column_types(Path(dataset.storage_path))
    saved = (message.result_metadata or {}).get("tables") or {}
    if saved and body.use_as_example:
        raise HTTPException(422, detail="A query over several datasets cannot be an example yet")
    others = load_tables(db, user, {n: UUID(i) for n, i in saved.items()}) if correction else {}
    if correction:
        try:
            correction = sql = validate_sql(
                correction,
                columns,
                table_name=TABLE_NAME,
                others={name: table.columns for name, table in others.items()},
            )
        except SQLValidationError as exc:
            raise HTTPException(422, detail=f"The corrected query does not work: {exc}") from None

    example = None
    if body.use_as_example:
        question = question_of(message)
        if sql is None or question is None:
            raise HTTPException(422, detail="Add a corrected query to use this as an example")
        example = make_example(question, sql, columns).model_dump()

    feedback = message.feedback or Feedback(owner_id=user.id, message_id=message.id)
    feedback.rating = body.rating
    feedback.correction = correction
    feedback.use_as_example = body.use_as_example
    feedback.example = example
    db.add(feedback)
    db.commit()
    return feedback


@router.delete(
    "/{conversation_id}/messages/{message_id}/feedback", status_code=status.HTTP_204_NO_CONTENT
)
def withdraw_feedback(
    conversation_id: UUID, message_id: UUID, db: DatabaseSession, user: AuthenticatedUser
) -> Response:
    """Remove a rating, and the example made from it."""
    message = _answer(db, conversation_id, message_id, user.id)
    if message.feedback is not None:
        db.delete(message.feedback)
        db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{conversation_id}/export", response_class=Response)
def export_conversation(
    conversation_id: UUID,
    db: DatabaseSession,
    user: AuthenticatedUser,
    format: Literal["ipynb", "py", "html"] = "ipynb",
) -> Response:
    """The questions, SQL or code, results and charts as a file that can be run again."""
    conversation = _owned(db, conversation_id, user.id)
    steps = steps_from_messages(conversation.messages)
    if format == "html":
        report = to_html(conversation.title, conversation_sections(steps))
        return HTMLResponse(report, headers=attachment(conversation.title, format))
    name = conversation.dataset.name if conversation.dataset else "dataset"
    data_file = f"{safe_stem(name)}.parquet"
    others = {}
    for step in steps:
        for table, dataset_id in step.tables.items():
            dataset = db.get(Dataset, UUID(dataset_id))
            owned = dataset is not None and dataset.owner_id == user.id
            others[table] = f"{safe_stem(dataset.name if dataset and owned else table)}.parquet"
    cells = build_cells(conversation.title, data_file, steps, others)
    content, media_type = (
        (to_notebook(cells), "application/x-ipynb+json")
        if format == "ipynb"
        else (to_script(cells), "text/x-python")
    )
    return Response(content, media_type=media_type, headers=attachment(conversation.title, format))


@router.delete("/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_conversation(
    conversation_id: UUID, db: DatabaseSession, user: AuthenticatedUser
) -> Response:
    db.delete(_owned(db, conversation_id, user.id))
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
