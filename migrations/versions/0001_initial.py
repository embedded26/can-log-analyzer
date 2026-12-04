"""initial schema: dbc_files, analysis_runs, frames, signal_values, findings, bus_load_windows

Revision ID: 0001
Revises:
Create Date: 2026-12-01
"""
import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "dbc_files",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("filename", sa.String(255), nullable=False),
        sa.Column("content", sa.Text, nullable=False),
        sa.Column("message_count", sa.Integer, nullable=False, server_default="0"),
        sa.Column("uploaded_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
    )

    op.create_table(
        "analysis_runs",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column(
            "dbc_id", sa.Integer, sa.ForeignKey("dbc_files.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("log_filename", sa.String(255), nullable=False),
        sa.Column("bitrate_bps", sa.Integer, nullable=False, server_default="500000"),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("total_frames", sa.Integer, nullable=False, server_default="0"),
        sa.Column("duration_s", sa.Float, nullable=False, server_default="0"),
        sa.Column("avg_bus_load_pct", sa.Float, nullable=False, server_default="0"),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now()),
        sa.Column("finished_at", sa.DateTime(timezone=True)),
    )

    op.create_table(
        "frames",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "run_id",
            sa.Integer,
            sa.ForeignKey("analysis_runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("timestamp_s", sa.Float, nullable=False),
        sa.Column("can_id", sa.Integer, nullable=False),
        sa.Column("dlc", sa.Integer, nullable=False),
        sa.Column("data_hex", sa.String(32), nullable=False),
        sa.Column("interface", sa.String(32), nullable=False, server_default="can0"),
        sa.Column("message_name", sa.String(128)),
        sa.Column("decode_status", sa.String(16), nullable=False, server_default="decoded"),
    )
    op.create_index("ix_frames_run_ts", "frames", ["run_id", "timestamp_s"])

    op.create_table(
        "signal_values",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "frame_id", sa.Integer, sa.ForeignKey("frames.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "run_id",
            sa.Integer,
            sa.ForeignKey("analysis_runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("timestamp_s", sa.Float, nullable=False),
        sa.Column("signal_name", sa.String(128), nullable=False),
        sa.Column("value", sa.Float, nullable=False),
        sa.Column("unit", sa.String(32), nullable=False, server_default=""),
    )
    op.create_index("ix_signal_values_run_name", "signal_values", ["run_id", "signal_name"])

    op.create_table(
        "findings",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "run_id",
            sa.Integer,
            sa.ForeignKey("analysis_runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("timestamp_s", sa.Float, nullable=False),
        sa.Column("severity", sa.String(16), nullable=False),
        sa.Column("category", sa.String(32), nullable=False),
        sa.Column("can_id", sa.Integer),
        sa.Column("message_name", sa.String(128)),
        sa.Column("signal_name", sa.String(128)),
        sa.Column("description", sa.Text, nullable=False),
        sa.Column("details", sa.JSON, nullable=False, server_default="{}"),
    )
    op.create_index("ix_findings_run_category", "findings", ["run_id", "category"])

    op.create_table(
        "bus_load_windows",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column(
            "run_id",
            sa.Integer,
            sa.ForeignKey("analysis_runs.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("window_start_s", sa.Float, nullable=False),
        sa.Column("window_end_s", sa.Float, nullable=False),
        sa.Column("frame_count", sa.Integer, nullable=False),
        sa.Column("bit_count", sa.Integer, nullable=False),
        sa.Column("load_pct", sa.Float, nullable=False),
    )
    op.create_index("ix_bus_load_run_start", "bus_load_windows", ["run_id", "window_start_s"])


def downgrade() -> None:
    op.drop_table("bus_load_windows")
    op.drop_table("findings")
    op.drop_table("signal_values")
    op.drop_table("frames")
    op.drop_table("analysis_runs")
    op.drop_table("dbc_files")
