"""refresh_run table and scheme.latest_nav_date

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-16 00:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "0004"
down_revision: Union[str, None] = "0003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("scheme", sa.Column("latest_nav_date", sa.Date(), nullable=True))
    op.create_index("ix_scheme_latest_nav_date", "scheme", ["latest_nav_date"])
    # One-time fill from the prices we already hold.
    op.execute(
        """
        UPDATE scheme s
        SET latest_nav_date = n.newest
        FROM (SELECT scheme_id, max(nav_date) AS newest
              FROM nav_history_daily GROUP BY scheme_id) n
        WHERE n.scheme_id = s.id
        """
    )
    op.create_table(
        "refresh_run",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=True),
        sa.Column("started_at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("finished_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("source_date", sa.Date(), nullable=True),
        sa.Column("schemes_created", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("schemes_updated", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("nav_rows_added", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("schemes_deactivated", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("history_loaded", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("note", sa.Text(), nullable=True),
    )
    op.create_index("ix_refresh_run_started_at", "refresh_run", ["started_at"])


def downgrade() -> None:
    op.drop_index("ix_refresh_run_started_at", table_name="refresh_run")
    op.drop_table("refresh_run")
    op.drop_index("ix_scheme_latest_nav_date", table_name="scheme")
    op.drop_column("scheme", "latest_nav_date")
