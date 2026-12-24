from datetime import datetime
from typing import TYPE_CHECKING, Any
from uuid import UUID, uuid4

from sqlalchemy import JSON, BigInteger, DateTime, ForeignKey, Integer, String, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base

if TYPE_CHECKING:
    from app.models.conversation import Conversation
    from app.models.user import User


class Dataset(Base):
    __tablename__ = "datasets"

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=uuid4)
    owner_id: Mapped[UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(255))
    original_filename: Mapped[str] = mapped_column(String(255))
    storage_path: Mapped[str] = mapped_column(String(1024))
    # Set once the data was cleaned. `storage_path` is then the cleaned copy.
    original_path: Mapped[str | None] = mapped_column(String(1024))
    cleaning_log: Mapped[list[dict[str, Any]] | None] = mapped_column(JSON)
    file_format: Mapped[str] = mapped_column(String(32))
    file_size_bytes: Mapped[int] = mapped_column(BigInteger)
    row_count: Mapped[int | None] = mapped_column(BigInteger)
    column_count: Mapped[int | None] = mapped_column(Integer)
    profile: Mapped[dict[str, Any] | None] = mapped_column(JSON)
    column_descriptions: Mapped[dict[str, str] | None] = mapped_column(JSON, default=dict)
    metrics: Mapped[dict[str, str] | None] = mapped_column(JSON, default=dict)
    # Columns hidden from models. None means that masking is off.
    masked_columns: Mapped[list[str] | None] = mapped_column(JSON(none_as_null=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    owner: Mapped["User"] = relationship(back_populates="datasets")
    conversations: Mapped[list["Conversation"]] = relationship(back_populates="dataset")
