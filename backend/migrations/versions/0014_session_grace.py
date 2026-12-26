"""Store until when a renewed session token may be used once more. Null means never."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0014_session_grace"
down_revision: str | None = "0013_dashboard_tables"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "revoked_refresh_tokens",
        sa.Column("reusable_until", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("revoked_refresh_tokens", "reusable_until")
