"""Read-only links to a dashboard, which expire and can be revoked."""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta
from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Response, status
from sqlalchemy import delete, select

from app.api.v1.dashboards import owned_dashboard
from app.api.v1.datasets import AuthenticatedUser, DatabaseSession
from app.api.v1.limits import can_share
from app.models import ShareLink
from app.schemas.share import (
    ShareCreate,
    ShareCreated,
    SharedDashboard,
    SharedItem,
    ShareItem,
    ShareListResponse,
)

router = APIRouter(tags=["sharing"])
MAX_LINKS = 20


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


@router.get("/dashboards/{dashboard_id}/shares", response_model=ShareListResponse)
def list_shares(
    dashboard_id: UUID, db: DatabaseSession, user: AuthenticatedUser
) -> ShareListResponse:
    """The links that still work."""
    owned_dashboard(db, dashboard_id, user)
    links = db.scalars(
        select(ShareLink)
        .where(ShareLink.dashboard_id == dashboard_id, ShareLink.expires_at > datetime.now(UTC))
        .order_by(ShareLink.expires_at)
    )
    return ShareListResponse(items=[ShareItem.model_validate(link) for link in links])


@router.post(
    "/dashboards/{dashboard_id}/shares",
    response_model=ShareCreated,
    status_code=201,
    dependencies=[Depends(can_share)],
)
def create_share(
    dashboard_id: UUID, body: ShareCreate, db: DatabaseSession, user: AuthenticatedUser
) -> ShareCreated:
    dashboard = owned_dashboard(db, dashboard_id, user)
    now = datetime.now(UTC)
    db.execute(
        delete(ShareLink).where(ShareLink.dashboard_id == dashboard_id, ShareLink.expires_at <= now)
    )
    db.refresh(dashboard)
    if len(dashboard.share_links) >= MAX_LINKS:
        raise HTTPException(409, detail=f"A dashboard can have at most {MAX_LINKS} links")
    token = secrets.token_urlsafe(32)
    link = ShareLink(
        dashboard_id=dashboard_id,
        token_hash=_hash(token),
        created_at=now,
        expires_at=now + timedelta(days=body.expires_in_days),
    )
    db.add(link)
    db.commit()
    return ShareCreated(
        id=link.id, created_at=link.created_at, expires_at=link.expires_at, token=token
    )


@router.delete("/dashboards/{dashboard_id}/shares/{share_id}", status_code=204)
def revoke_share(
    dashboard_id: UUID, share_id: UUID, db: DatabaseSession, user: AuthenticatedUser
) -> Response:
    owned_dashboard(db, dashboard_id, user)
    link = db.get(ShareLink, share_id)
    if link is None or link.dashboard_id != dashboard_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Link not found")
    db.delete(link)
    db.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/shared", response_model=SharedDashboard)
def view_shared(
    db: DatabaseSession,
    response: Response,
    token: Annotated[str, Header(alias="X-Share-Token", max_length=200)],
) -> SharedDashboard:
    """A shared dashboard, without signing in.

    The token travels in a header because URLs end up in access logs.
    """
    link = db.scalar(
        select(ShareLink).where(
            ShareLink.token_hash == _hash(token), ShareLink.expires_at > datetime.now(UTC)
        )
    )
    if link is None:
        # The same answer for a wrong, expired and revoked link.
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="This link has expired or is wrong")
    response.headers["Cache-Control"] = "no-store"
    items = [SharedItem.model_validate(item) for item in link.dashboard.items]
    return SharedDashboard(name=link.dashboard.name, items=items, expires_at=link.expires_at)
