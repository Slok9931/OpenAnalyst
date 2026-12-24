"""Keep the original file of a cleaned dataset, and the steps that were applied to it."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0006_cleaning"
down_revision: str | None = "0005_feedback"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("datasets", sa.Column("original_path", sa.String(length=1024), nullable=True))
    op.add_column("datasets", sa.Column("cleaning_log", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("datasets") as batch_op:
        batch_op.drop_column("cleaning_log")
        batch_op.drop_column("original_path")
