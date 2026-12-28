"""count the log lines that were skipped in a run

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-28
"""
import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "analysis_runs",
        sa.Column("skipped_lines", sa.JSON, nullable=False, server_default="{}"),
    )


def downgrade() -> None:
    with op.batch_alter_table("analysis_runs") as batch:
        batch.drop_column("skipped_lines")
