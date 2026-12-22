from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Response, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.v1.providers import AuthenticatedUser, DatabaseSession
from app.data.conversations import get_owned_conversation
from app.models import Conversation
from app.schemas.conversation import (
    ConversationDetail,
    ConversationItem,
    ConversationListResponse,
)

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
    return ConversationDetail.model_validate(_owned(db, conversation_id, user.id))


@router.delete("/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_conversation(
    conversation_id: UUID, db: DatabaseSession, user: AuthenticatedUser
) -> Response:
    db.delete(_owned(db, conversation_id, user.id))
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)
