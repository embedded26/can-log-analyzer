"""runs that wait for the worker, CAN FD frames, findings and bus load per interface

On PostgreSQL this rewrites frames and signal_values and locks them meanwhile.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-29
"""
import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

RUN_COLUMNS = (
    ("log_data", sa.LargeBinary, True, None),
    ("log_format", sa.String(16), False, "auto"),
    ("data_bitrate_bps", sa.Integer, False, "2000000"),
    ("window_s", sa.Float, False, "1"),
    ("missing_timeout_factor", sa.Float, False, "3"),
    ("attempts", sa.Integer, False, "0"),
    ("error", sa.Text, True, None),
)


def _is_postgresql() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def _set_id_types(name: str) -> None:
    # SQLite integers are 64-bit already.
    if _is_postgresql():
        op.execute(f"ALTER TABLE frames ALTER COLUMN id TYPE {name}")
        op.execute(f"ALTER SEQUENCE frames_id_seq AS {name}")
        op.execute(
            f"ALTER TABLE signal_values ALTER COLUMN id TYPE {name}, "
            f"ALTER COLUMN frame_id TYPE {name}"
        )
        op.execute(f"ALTER SEQUENCE signal_values_id_seq AS {name}")


def upgrade() -> None:
    for name, type_, nullable, default in RUN_COLUMNS:
        op.add_column(
            "analysis_runs", sa.Column(name, type_, nullable=nullable, server_default=default)
        )

    for name in ("is_extended", "is_fd"):
        op.add_column(
            "frames", sa.Column(name, sa.Boolean, nullable=False, server_default=sa.false())
        )
    op.execute("UPDATE frames SET is_extended = true WHERE can_id > 2047")
    if _is_postgresql():
        op.execute("ALTER TABLE frames ALTER COLUMN data_hex TYPE varchar(128)")
    else:
        with op.batch_alter_table("frames") as batch:
            batch.alter_column("data_hex", existing_type=sa.String(32), type_=sa.String(128))

    with op.batch_alter_table("signal_values") as batch:
        batch.alter_column("value", existing_type=sa.Float, nullable=True)
    op.add_column("findings", sa.Column("interface", sa.String(32)))
    op.add_column(
        "bus_load_windows",
        sa.Column("interface", sa.String(32), nullable=False, server_default="can0"),
    )
    op.create_index("ix_signal_values_frame", "signal_values", ["frame_id"])
    _set_id_types("bigint")


def downgrade() -> None:
    """CAN FD data is cut to 16 bytes, because the old column holds no more."""
    _set_id_types("integer")
    op.execute("DELETE FROM signal_values WHERE value IS NULL")
    with op.batch_alter_table("signal_values") as batch:
        batch.alter_column("value", existing_type=sa.Float, nullable=False)
    op.drop_index("ix_signal_values_frame", "signal_values")
    with op.batch_alter_table("bus_load_windows") as batch:
        batch.drop_column("interface")
    with op.batch_alter_table("findings") as batch:
        batch.drop_column("interface")
    op.execute("UPDATE frames SET data_hex = substr(data_hex, 1, 32)")
    with op.batch_alter_table("frames") as batch:
        batch.alter_column("data_hex", existing_type=sa.String(128), type_=sa.String(32))
        batch.drop_column("is_fd")
        batch.drop_column("is_extended")
    with op.batch_alter_table("analysis_runs") as batch:
        for name, *_ in reversed(RUN_COLUMNS):
            batch.drop_column(name)
