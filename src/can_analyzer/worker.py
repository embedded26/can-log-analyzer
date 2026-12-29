"""Analyse uploaded logs in the background.

The API stores an upload as a pending run and answers at once. This process takes the oldest
one, analyses it and stores all results in one transaction, so a run never shows part of its
results. On PostgreSQL several workers can run side by side.

Usage:
    python -m can_analyzer.worker [--check]
"""

from __future__ import annotations

import logging
import math
import signal
import sys
import threading
import time
import zlib
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import insert, select
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session

from can_analyzer.config import Settings, get_settings
from can_analyzer.db.models import (
    COMPLETED,
    FAILED,
    PENDING,
    RUNNING,
    AnalysisRun,
    BusLoadWindow,
    Finding,
    Frame,
    SignalValue,
)
from can_analyzer.db.session import session_factory
from can_analyzer.logging_config import configure_logging, log_extra
from can_analyzer.services.bus_load import TooManyWindowsError
from can_analyzer.services.dbc_service import DbcParseError, load_dbc
from can_analyzer.services.fault_detection import FrameRecord, run_analysis
from can_analyzer.services.log_parser import LogParseError, parse_log

log = logging.getLogger("can_analyzer.worker")

ROW_BATCH = 1000
MAX_ATTEMPTS = 3
HEARTBEAT_LIMIT_S = 300.0  # reading a very large log takes a while


class Stopped(Exception):
    """The worker was asked to stop in the middle of a run."""


class ResultWriter:
    """Inserts decoded frames in batches, so that a long log does not fill the memory."""

    def __init__(self, worker: Worker, db: Session, run_id: int) -> None:
        self.worker = worker
        self.db = db
        self.run_id = run_id
        self.records: list[FrameRecord] = []

    def add(self, record: FrameRecord) -> None:
        self.records.append(record)
        if len(self.records) >= ROW_BATCH:
            self.flush()

    def flush(self) -> None:
        self.worker.beat()
        if self.worker.stopping:
            raise Stopped
        if not self.records:
            return
        frame_ids = self.db.scalars(
            insert(Frame).returning(Frame.id, sort_by_parameter_order=True),
            [
                {
                    "run_id": self.run_id,
                    "timestamp_s": r.timestamp_s,
                    "can_id": r.can_id,
                    "dlc": r.dlc,
                    "data_hex": r.data_hex,
                    "interface": r.interface,
                    "is_extended": r.is_extended,
                    "is_fd": r.is_fd,
                    "message_name": r.message_name,
                    "decode_status": r.decode_status,
                }
                for r in self.records
            ],
        ).all()
        signals = [
            {
                "frame_id": frame_id,
                "run_id": self.run_id,
                "timestamp_s": r.timestamp_s,
                "signal_name": s.name,
                "value": s.value if math.isfinite(s.value) else None,
                "unit": s.unit,
            }
            for frame_id, r in zip(frame_ids, self.records, strict=True)
            for s in r.signals
        ]
        if signals:
            self.db.execute(insert(SignalValue), signals)
        self.records.clear()


class Worker:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self._stop = threading.Event()

    @property
    def stopping(self) -> bool:
        return self._stop.is_set()

    def stop(self) -> None:
        self._stop.set()

    def beat(self) -> None:
        Path(self.settings.worker_heartbeat_file).touch()

    def run(self) -> None:
        log.info("worker started")
        while not self.stopping:
            busy = False
            try:
                self.beat()
                busy = self.run_once()
            except Exception:
                log.exception("could not process a run")
            if not busy:
                self._stop.wait(self.settings.worker_poll_interval_s)
        log.info("worker stopped")

    def run_once(self) -> bool:
        """Process the oldest waiting run. Returns False if there is none."""
        with session_factory()() as db:
            run_id = self._claim(db)
            if run_id is None:
                return False
            started = time.monotonic()
            run = self._lock(db, run_id)
            if run is None:
                return True  # another worker took it over in between
            attempt = run.attempts
            try:
                self._analyse(db, run)
            except (LogParseError, DbcParseError, TooManyWindowsError) as exc:
                db.rollback()
                self._end(db, run_id, attempt, FAILED, str(exc))
            except Stopped:
                db.rollback()
                self._end(db, run_id, attempt, PENDING)
            except OperationalError:
                raise  # the database went away; the run is tried again
            except Exception:
                log.exception("analysis failed", extra=log_extra(run_id=run_id))
                db.rollback()
                self._end(db, run_id, attempt, FAILED, "internal error; see the worker's log")
            else:
                log.info(
                    "run completed",
                    extra=log_extra(
                        run_id=run_id,
                        frames=run.total_frames,
                        seconds=round(time.monotonic() - started, 2),
                    ),
                )
            return True

    def _claim(self, db: Session) -> int | None:
        """Mark the oldest waiting run as running.

        A run that is being analysed is locked and therefore skipped. One that says "running"
        without a lock was left behind by a worker that died, so it is taken as well.
        """
        run = db.scalars(
            select(AnalysisRun)
            .where(AnalysisRun.status.in_([PENDING, RUNNING]))
            .order_by(AnalysisRun.id)
            .limit(1)
            .with_for_update(skip_locked=True)
        ).first()
        if run is None:
            return None
        if run.attempts >= MAX_ATTEMPTS:
            # Such as a log that needs more memory than the worker has.
            message = f"the analysis was interrupted {MAX_ATTEMPTS} times"
            self._finish(run, FAILED, message)
        else:
            run.status = RUNNING
            run.attempts += 1
        run_id = run.id
        db.commit()
        return run_id

    def _lock(self, db: Session, run_id: int, attempt: int | None = None) -> AnalysisRun | None:
        """Hold the run until the next commit or rollback."""
        stmt = (
            select(AnalysisRun)
            .where(AnalysisRun.id == run_id, AnalysisRun.status == RUNNING)
            .with_for_update(skip_locked=True, of=AnalysisRun)
            .execution_options(populate_existing=True)
        )
        if attempt is not None:
            stmt = stmt.where(AnalysisRun.attempts == attempt)
        return db.scalars(stmt).first()

    def _end(
        self, db: Session, run_id: int, attempt: int, status: str, error: str | None = None
    ) -> None:
        run = self._lock(db, run_id, attempt)
        if run is None:
            return
        if status == PENDING:
            run.status = PENDING
            run.attempts -= 1  # a planned stop is not the log's fault
        else:
            self._finish(run, status, error)
        db.commit()
        log.warning("run ended", extra=log_extra(run_id=run_id, status=status, error=error))

    @staticmethod
    def _finish(run: AnalysisRun, status: str, error: str | None = None) -> None:
        run.status = status
        run.error = error
        run.finished_at = datetime.now(UTC)
        run.log_data = None

    def _analyse(self, db: Session, run: AnalysisRun) -> None:
        packed = db.scalar(select(AnalysisRun.log_data).where(AnalysisRun.id == run.id))
        if packed is None:
            raise LogParseError("the uploaded log is no longer stored")
        text = zlib.decompress(packed).decode("utf-8")
        del packed
        can_db = load_dbc(run.dbc.content)
        parsed = parse_log(text, fmt=run.log_format)
        del text
        self.beat()

        writer = ResultWriter(self, db, run.id)
        result = run_analysis(
            can_db,
            parsed.frames,
            bitrate_bps=run.bitrate_bps,
            data_bitrate_bps=run.data_bitrate_bps,
            missing_timeout_factor=run.missing_timeout_factor,
            window_s=run.window_s,
            on_frame=writer.add,
        )
        writer.flush()

        findings = [
            {
                "run_id": run.id,
                "timestamp_s": f.timestamp_s,
                "severity": f.severity,
                "category": f.category,
                "can_id": f.can_id,
                "interface": f.interface,
                "message_name": f.message_name,
                "signal_name": f.signal_name,
                "description": f.description,
                "details": f.details,
            }
            for f in result.findings
        ]
        windows = [
            {
                "run_id": run.id,
                "interface": s.interface,
                "window_start_s": s.window_start_s,
                "window_end_s": s.window_end_s,
                "frame_count": s.frame_count,
                "bit_count": s.bit_count,
                "load_pct": s.load_pct,
            }
            for s in result.bus_load
        ]
        for model, rows in ((Finding, findings), (BusLoadWindow, windows)):
            for start in range(0, len(rows), ROW_BATCH):
                self.beat()
                db.execute(insert(model), rows[start : start + ROW_BATCH])

        run.total_frames = result.total_frames
        run.skipped_lines = dict(parsed.skipped)
        run.duration_s = round(result.duration_s, 3)
        run.avg_bus_load_pct = result.avg_bus_load_pct
        self._finish(run, COMPLETED)
        db.commit()


def heartbeat_is_fresh(settings: Settings) -> bool:
    """Whether a worker on this machine was active recently."""
    try:
        age = time.time() - Path(settings.worker_heartbeat_file).stat().st_mtime
    except FileNotFoundError:
        return False
    return age < HEARTBEAT_LIMIT_S + 3 * settings.worker_poll_interval_s


def main() -> None:
    settings = get_settings()
    if "--check" in sys.argv[1:]:
        sys.exit(0 if heartbeat_is_fresh(settings) else 1)
    configure_logging(settings.log_level)
    worker = Worker(settings)
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: worker.stop())
    worker.run()


if __name__ == "__main__":
    main()
