"""ORM models: DBC files, analysis runs, decoded frames/signals, findings and bus-load samples."""

from datetime import UTC, datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from can_analyzer.db.base import Base

# A long capture holds millions of signal values, so 32-bit ids would run out.
BigId = BigInteger().with_variant(Integer, "sqlite")

PENDING, RUNNING, COMPLETED, FAILED = "pending", "running", "completed", "failed"


def utcnow() -> datetime:
    return datetime.now(UTC)


class DbcFile(Base):
    """A DBC (CAN database) file, stored verbatim so it can be re-parsed on demand."""

    __tablename__ = "dbc_files"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    filename: Mapped[str] = mapped_column(String(255), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    message_count: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)

    runs: Mapped[list["AnalysisRun"]] = relationship(back_populates="dbc")


class AnalysisRun(Base):
    """One execution of the decode/fault-detection pipeline against a log file."""

    __tablename__ = "analysis_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    dbc_id: Mapped[int] = mapped_column(ForeignKey("dbc_files.id", ondelete="CASCADE"))
    log_filename: Mapped[str] = mapped_column(String(255), nullable=False)
    bitrate_bps: Mapped[int] = mapped_column(Integer, default=500_000, nullable=False)
    status: Mapped[str] = mapped_column(String(16), default=PENDING, nullable=False)
    total_frames: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    # Log lines without a CAN data frame, by reason, e.g. {"remote": 3}.
    skipped_lines: Mapped[dict[str, int]] = mapped_column(JSON, default=dict, nullable=False)
    duration_s: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    avg_bus_load_pct: Mapped[float] = mapped_column(Float, default=0.0, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # What the worker needs. The compressed log is removed once the run has ended.
    log_data: Mapped[bytes | None] = mapped_column(LargeBinary, deferred=True)
    log_format: Mapped[str] = mapped_column(String(16), default="auto", nullable=False)
    data_bitrate_bps: Mapped[int] = mapped_column(Integer, default=2_000_000, nullable=False)
    window_s: Mapped[float] = mapped_column(Float, default=1.0, nullable=False)
    missing_timeout_factor: Mapped[float] = mapped_column(Float, default=3.0, nullable=False)
    attempts: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error: Mapped[str | None] = mapped_column(Text)

    dbc: Mapped[DbcFile] = relationship(back_populates="runs")
    frames: Mapped[list["Frame"]] = relationship(back_populates="run", cascade="all, delete-orphan")
    findings: Mapped[list["Finding"]] = relationship(
        back_populates="run", cascade="all, delete-orphan"
    )
    bus_load_windows: Mapped[list["BusLoadWindow"]] = relationship(
        back_populates="run", cascade="all, delete-orphan"
    )


class Frame(Base):
    """A single decoded (or undecodable) CAN frame read from the log."""

    __tablename__ = "frames"
    __table_args__ = (Index("ix_frames_run_ts", "run_id", "timestamp_s"),)

    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("analysis_runs.id", ondelete="CASCADE"))
    timestamp_s: Mapped[float] = mapped_column(Float, nullable=False)
    can_id: Mapped[int] = mapped_column(Integer, nullable=False)
    dlc: Mapped[int] = mapped_column(Integer, nullable=False)
    data_hex: Mapped[str] = mapped_column(String(128), nullable=False)
    interface: Mapped[str] = mapped_column(String(32), default="can0", nullable=False)
    is_extended: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    is_fd: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    message_name: Mapped[str | None] = mapped_column(String(128))
    decode_status: Mapped[str] = mapped_column(String(16), default="decoded", nullable=False)

    run: Mapped[AnalysisRun] = relationship(back_populates="frames")
    signals: Mapped[list["SignalValue"]] = relationship(
        back_populates="frame", cascade="all, delete-orphan"
    )


class SignalValue(Base):
    """A single decoded signal value belonging to a frame."""

    __tablename__ = "signal_values"
    __table_args__ = (
        Index("ix_signal_values_run_name", "run_id", "signal_name"),
        Index("ix_signal_values_frame", "frame_id"),
    )

    id: Mapped[int] = mapped_column(BigId, primary_key=True)
    frame_id: Mapped[int] = mapped_column(ForeignKey("frames.id", ondelete="CASCADE"))
    run_id: Mapped[int] = mapped_column(ForeignKey("analysis_runs.id", ondelete="CASCADE"))
    timestamp_s: Mapped[float] = mapped_column(Float, nullable=False)
    signal_name: Mapped[str] = mapped_column(String(128), nullable=False)
    value: Mapped[float | None] = mapped_column(Float)  # NULL for NaN or infinity
    unit: Mapped[str] = mapped_column(String(32), default="", nullable=False)

    frame: Mapped[Frame] = relationship(back_populates="signals")


class Finding(Base):
    """A fault-detection result: DLC mismatch, unknown ID, out-of-range value, etc."""

    __tablename__ = "findings"
    __table_args__ = (Index("ix_findings_run_category", "run_id", "category"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("analysis_runs.id", ondelete="CASCADE"))
    timestamp_s: Mapped[float] = mapped_column(Float, nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False)  # info|warning|critical
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    can_id: Mapped[int | None] = mapped_column(Integer)
    message_name: Mapped[str | None] = mapped_column(String(128))
    signal_name: Mapped[str | None] = mapped_column(String(128))
    interface: Mapped[str | None] = mapped_column(String(32))
    description: Mapped[str] = mapped_column(Text, nullable=False)
    details: Mapped[dict] = mapped_column(JSON, default=dict)

    run: Mapped[AnalysisRun] = relationship(back_populates="findings")


class BusLoadWindow(Base):
    """Bus utilisation for a fixed time window within a run."""

    __tablename__ = "bus_load_windows"
    __table_args__ = (Index("ix_bus_load_run_start", "run_id", "window_start_s"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("analysis_runs.id", ondelete="CASCADE"))
    interface: Mapped[str] = mapped_column(String(32), default="can0", nullable=False)
    window_start_s: Mapped[float] = mapped_column(Float, nullable=False)
    window_end_s: Mapped[float] = mapped_column(Float, nullable=False)
    frame_count: Mapped[int] = mapped_column(Integer, nullable=False)
    bit_count: Mapped[int] = mapped_column(Integer, nullable=False)
    load_pct: Mapped[float] = mapped_column(Float, nullable=False)

    run: Mapped[AnalysisRun] = relationship(back_populates="bus_load_windows")
