"""add isin and master_synced_at to scheme

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-10 00:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "0002"
down_revision: Union[str, None] = "0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("scheme", sa.Column("isin", sa.String(20), nullable=True))
    op.add_column("scheme", sa.Column("master_synced_at", sa.TIMESTAMP(timezone=True), nullable=True))
    op.create_index("ix_scheme_isin", "scheme", ["isin"])


def downgrade() -> None:
    op.drop_index("ix_scheme_isin", table_name="scheme")
    op.drop_column("scheme", "master_synced_at")
    op.drop_column("scheme", "isin")
