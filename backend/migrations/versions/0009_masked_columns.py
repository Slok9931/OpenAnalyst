"""Remember which columns of a dataset are hidden from the model."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0009_masked_columns"
down_revision: str | None = "0008_share_links"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("datasets") as batch:
        batch.add_column(sa.Column("masked_columns", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("datasets") as batch:
        batch.drop_column("masked_columns")
