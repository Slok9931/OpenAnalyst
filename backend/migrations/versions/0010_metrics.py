"""Store metrics that are defined once and used for every matching dataset."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0010_metrics"
down_revision: str | None = "0009_masked_columns"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "metrics",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("owner_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=60), nullable=False),
        sa.Column("name_key", sa.String(length=120), nullable=False),
        sa.Column("expression", sa.String(length=250), nullable=False),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False
        ),
        sa.ForeignKeyConstraint(["owner_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("owner_id", "name_key"),
    )
    op.create_index("ix_metrics_owner_id", "metrics", ["owner_id"])


def downgrade() -> None:
    op.drop_table("metrics")
