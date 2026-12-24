from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from sqlalchemy import DateTime, ForeignKey, String, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base

if TYPE_CHECKING:
    from app.models.dashboard import Dashboard


class ShareLink(Base):
    """Read access to one dashboard, for whoever holds the token. Only its hash is stored."""

    __tablename__ = "share_links"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    dashboard_id: Mapped[UUID] = mapped_column(
        ForeignKey("dashboards.id", ondelete="CASCADE"), index=True
    )
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    dashboard: Mapped["Dashboard"] = relationship(back_populates="share_links")
