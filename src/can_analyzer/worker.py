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
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import func, insert, select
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
from can_analyzer.db.session import get_engine, session_factory
from can_analyzer.logging_config import configure_logging, log_extra
from can_analyzer.services.bus_load import TooManyWindowsError
from can_analyzer.services.dbc_service import DbcParseError, load_dbc
from can_analyzer.services.fault_detection import FindingRecord, FrameRecord, run_analysis
from can_analyzer.services.log_parser import LogParseError, parse_log

log = logging.getLogger("can_analyzer.worker")

ROW_BATCH = 1000
NAME_LENGTH = 128
UNIT_LENGTH = 32
MAX_ATTEMPTS = 3
CLAIM_LOCK = 0x43414E  # any number that nothing else in this database uses
HEARTBEAT_LIMIT_S = 300.0  # reading a very large log takes a while


class Stopped(Exception):
    """The worker was asked to stop in the middle of a run."""


@contextmanager
def _one_worker_at_a_time() -> Iterator[None]:
    """Hold back the other workers until a claimed run is locked.

    The claim is committed first, so that it survives a crash. Until the lock is taken, the run
    looks like one that a dead worker left behind, and two busy workers would take it from each
    other until its attempts are used up. PostgreSQL drops this lock if the worker dies.
    """
    engine = get_engine()
    if engine.dialect.name != "postgresql":
        yield
        return
    with engine.begin() as connection:
        connection.execute(select(func.pg_advisory_xact_lock(CLAIM_LOCK)))
        yield


def _cut(text: str | None, length: int) -> str | None:
    """A DBC file may hold longer names and units than the columns of the database."""
    return text[:length] if text else text


class ResultWriter:
    """Inserts frames and findings in batches, so that a long log does not fill the memory."""

    def __init__(self, worker: Worker, db: Session, run_id: int) -> None:
        self.worker = worker
        self.db = db
        self.run_id = run_id
        self.records: list[FrameRecord] = []
        self.findings: list[dict[str, Any]] = []

    def add(self, record: FrameRecord) -> None:
        self.records.append(record)
        if len(self.records) >= ROW_BATCH:
            self.flush()

    def add_finding(self, f: FindingRecord) -> None:
        self.findings.append(
            {
                "run_id": self.run_id,
                "timestamp_s": f.timestamp_s,
                "severity": f.severity,
                "category": f.category,
                "can_id": f.can_id,
                "interface": f.interface,
                "message_name": _cut(f.message_name, NAME_LENGTH),
                "signal_name": _cut(f.signal_name, NAME_LENGTH),
                "description": f.description,
                "details": f.details,
            }
        )
        if len(self.findings) >= ROW_BATCH:
            self.flush()

    def flush(self) -> None:
        self.worker.beat()
        if self.worker.stopping:
            raise Stopped
        if self.findings:
            self.db.execute(insert(Finding), self.findings)
            self.findings.clear()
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
                    "message_name": _cut(r.message_name, NAME_LENGTH),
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
                "signal_name": _cut(s.name, NAME_LENGTH),
                "value": s.value if math.isfinite(s.value) else None,
                "unit": _cut(s.unit, UNIT_LENGTH),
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
            with _one_worker_at_a_time():
                run_id = self._claim(db)
                if run_id is None:
                    return False
                run = self._lock(db, run_id)
            started = time.monotonic()
            if run is None:
                return True  # another worker took it over in between
            attempt = run.attempts
            try:
                self._analyse(db, run)
            except (LogParseError, DbcParseError, TooManyWindowsError) as exc:
                self._end(db, run_id, attempt, FAILED, str(exc))
            except Stopped:
                self._end(db, run_id, attempt, PENDING)
            except OperationalError:
                raise  # the database went away; the run is tried again
            except Exception:
                log.exception("analysis failed", extra=log_extra(run_id=run_id))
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
        """Drop the results so far and record why the run ended."""
        with _one_worker_at_a_time():
            db.rollback()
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
            on_finding=writer.add_finding,
        )
        writer.flush()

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
        for start in range(0, len(windows), ROW_BATCH):
            self.beat()
            db.execute(insert(BusLoadWindow), windows[start : start + ROW_BATCH])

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
