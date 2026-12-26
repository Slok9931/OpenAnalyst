"""Store which other datasets a pinned query reads. Null for a query over one dataset."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0013_dashboard_tables"
down_revision: str | None = "0012_demo_accounts"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("dashboard_items", sa.Column("tables", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("dashboard_items", "tables")
