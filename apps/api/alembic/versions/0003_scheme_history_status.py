"""track price history loading per scheme

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-14 00:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "0003"
down_revision: Union[str, None] = "0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("scheme", sa.Column("history_status", sa.String(20), nullable=True))
    op.add_column(
        "scheme", sa.Column("history_synced_at", sa.TIMESTAMP(timezone=True), nullable=True)
    )
    op.add_column("scheme", sa.Column("history_note", sa.Text(), nullable=True))
    op.create_index("ix_scheme_history_status", "scheme", ["history_status"])


def downgrade() -> None:
    op.drop_index("ix_scheme_history_status", table_name="scheme")
    op.drop_column("scheme", "history_note")
    op.drop_column("scheme", "history_synced_at")
    op.drop_column("scheme", "history_status")
