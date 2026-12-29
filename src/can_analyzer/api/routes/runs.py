"""Accept a CAN log for analysis against a stored DBC file, and report on the run."""

import zlib
from collections import Counter
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from can_analyzer.api.uploads import read_text_upload
from can_analyzer.config import get_settings
from can_analyzer.db.models import (
    PENDING,
    RUNNING,
    AnalysisRun,
    BusLoadWindow,
    DbcFile,
    Finding,
    Frame,
    SignalValue,
)
from can_analyzer.db.session import get_db
from can_analyzer.schemas import AnalysisRunOut, RunSummaryOut
from can_analyzer.services.bus_load import MIN_WINDOW_S

router = APIRouter(prefix="/api/v1/runs", tags=["runs"])


def _get_run(db: Session, run_id: int) -> AnalysisRun:
    run = db.get(AnalysisRun, run_id)
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "analysis run not found")
    return run


@router.get("", response_model=list[AnalysisRunOut])
def list_runs(
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    stmt = select(AnalysisRun).order_by(AnalysisRun.id.desc()).offset(offset).limit(limit)
    return db.scalars(stmt).all()


@router.post("", response_model=AnalysisRunOut, status_code=status.HTTP_202_ACCEPTED)
def create_run(
    dbc_id: int = Form(...),
    name: str = Form("analysis run", max_length=128),
    log_format: Literal["auto", "candump", "csv"] = Form("auto"),
    # CAN tops out at 1 Mbit/s, and the data phase of CAN FD at 8 Mbit/s.
    bitrate_bps: int | None = Form(None, gt=0, le=1_000_000),
    data_bitrate_bps: int | None = Form(None, gt=0, le=8_000_000),
    window_s: float | None = Form(None, ge=MIN_WINDOW_S, allow_inf_nan=False),
    missing_timeout_factor: float | None = Form(None, gt=1, allow_inf_nan=False),
    log_file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    """Store the log for the worker. Poll the run until it is completed or failed."""
    settings = get_settings()
    if db.get(DbcFile, dbc_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "DBC file not found")

    text = read_text_upload(log_file, "log file")
    run = AnalysisRun(
        name=name,
        dbc_id=dbc_id,
        log_filename=(log_file.filename or "log.txt")[:255],
        log_format=log_format,
        log_data=zlib.compress(text.encode("utf-8"), level=1),
        bitrate_bps=bitrate_bps or settings.bus_bitrate_bps,
        data_bitrate_bps=data_bitrate_bps or settings.bus_data_bitrate_bps,
        window_s=window_s or settings.bus_load_window_s,
        missing_timeout_factor=missing_timeout_factor or settings.missing_msg_timeout_factor,
        status=PENDING,
    )
    db.add(run)
    db.commit()
    return run


@router.get("/{run_id}", response_model=AnalysisRunOut)
def get_run(run_id: int, db: Session = Depends(get_db)):
    return _get_run(db, run_id)


@router.get("/{run_id}/summary", response_model=RunSummaryOut)
def get_run_summary(run_id: int, db: Session = Depends(get_db)):
    run = _get_run(db, run_id)
    counts = db.execute(
        select(Finding.severity, Finding.category, func.count())
        .where(Finding.run_id == run_id)
        .group_by(Finding.severity, Finding.category)
    ).all()
    by_severity: Counter[str] = Counter()
    by_category: Counter[str] = Counter()
    for severity, category, count in counts:
        by_severity[severity] += count
        by_category[category] += count
    peak = db.scalar(select(func.max(BusLoadWindow.load_pct)).where(BusLoadWindow.run_id == run_id))
    return RunSummaryOut(
        status=run.status,
        total_frames=run.total_frames,
        skipped_lines=run.skipped_lines,
        duration_s=run.duration_s,
        avg_bus_load_pct=run.avg_bus_load_pct,
        peak_bus_load_pct=peak or 0.0,
        finding_count=by_severity.total(),
        findings_by_severity=by_severity,
        findings_by_category=by_category,
    )


@router.delete("/{run_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_run(run_id: int, db: Session = Depends(get_db)):
    """Delete a run and everything that was stored for it."""
    _get_run(db, run_id)
    run = db.scalars(
        select(AnalysisRun)
        .where(AnalysisRun.id == run_id)
        .with_for_update(skip_locked=True)
        .execution_options(populate_existing=True)
    ).first()
    if run is None or run.status == RUNNING:
        raise HTTPException(status.HTTP_409_CONFLICT, "the run is being analysed")
    # Explicitly, because SQLite does not enforce foreign keys. Signals refer to frames.
    for model in (SignalValue, Frame, Finding, BusLoadWindow):
        db.execute(delete(model).where(model.run_id == run_id))
    db.execute(delete(AnalysisRun).where(AnalysisRun.id == run_id))
    db.commit()
