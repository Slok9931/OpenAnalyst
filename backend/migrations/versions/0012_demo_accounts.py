"""Store until when a demo account lives. Other accounts have no end."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0012_demo_accounts"
down_revision: str | None = "0011_billing"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("users", sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "expires_at")
