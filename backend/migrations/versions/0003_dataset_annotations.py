"""Store user-provided column descriptions and metric definitions on datasets.

Revision ID: 0003_dataset_annotations
Revises: 0002_revoked_refresh_tokens
Create Date: 2026-12-17
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003_dataset_annotations"
down_revision: str | None = "0002_revoked_refresh_tokens"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("datasets", sa.Column("column_descriptions", sa.JSON(), nullable=True))
    op.add_column("datasets", sa.Column("metrics", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("datasets") as batch_op:
        batch_op.drop_column("metrics")
        batch_op.drop_column("column_descriptions")
