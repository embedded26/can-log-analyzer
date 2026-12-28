"""Ingest a CAN log against a stored DBC file and run the full analysis pipeline."""

from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from can_analyzer.api.uploads import read_text_upload
from can_analyzer.config import get_settings
from can_analyzer.db.models import AnalysisRun, BusLoadWindow, DbcFile, Finding, Frame, SignalValue
from can_analyzer.db.session import get_db
from can_analyzer.schemas import AnalysisRunOut, RunSummaryOut
from can_analyzer.services.bus_load import TooManyWindowsError
from can_analyzer.services.dbc_service import load_dbc
from can_analyzer.services.fault_detection import FrameRecord, run_analysis
from can_analyzer.services.log_parser import LogParseError, parse_log
from can_analyzer.services.reporting import build_summary

router = APIRouter(prefix="/api/v1/runs", tags=["runs"])


FRAME_BATCH = 1000


def _frame_row(run_id: int, record: FrameRecord) -> Frame:
    return Frame(
        run_id=run_id,
        timestamp_s=record.timestamp_s,
        can_id=record.can_id,
        dlc=record.dlc,
        data_hex=record.data_hex,
        interface=record.interface,
        message_name=record.message_name,
        decode_status=record.decode_status,
        signals=[
            SignalValue(
                run_id=run_id,
                timestamp_s=record.timestamp_s,
                signal_name=sig.name,
                value=sig.value,
                unit=sig.unit,
            )
            for sig in record.signals
        ],
    )


def _get_run(db: Session, run_id: int) -> AnalysisRun:
    run = db.get(AnalysisRun, run_id)
    if run is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "analysis run not found")
    return run


@router.get("", response_model=list[AnalysisRunOut])
def list_runs(db: Session = Depends(get_db)):
    return db.scalars(select(AnalysisRun).order_by(AnalysisRun.id.desc())).all()


@router.post("", response_model=AnalysisRunOut, status_code=status.HTTP_201_CREATED)
def create_run(
    dbc_id: int = Form(...),
    name: str = Form("analysis run", max_length=128),
    log_format: Literal["auto", "candump", "csv"] = Form("auto"),
    bitrate_bps: int | None = Form(None, gt=0, le=1_000_000),  # classic CAN tops out at 1 Mbit/s
    window_s: float | None = Form(None, gt=0, allow_inf_nan=False),
    missing_timeout_factor: float | None = Form(None, gt=1, allow_inf_nan=False),
    log_file: UploadFile = File(...),
    db: Session = Depends(get_db),
):
    settings = get_settings()
    dbc_record = db.get(DbcFile, dbc_id)
    if dbc_record is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "DBC file not found")

    text = read_text_upload(log_file, "log file")
    try:
        can_db = load_dbc(dbc_record.content)
        parsed = parse_log(text, fmt=log_format)
    except LogParseError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from None

    effective_bitrate = bitrate_bps or settings.bus_bitrate_bps
    effective_window = window_s or settings.bus_load_window_s
    effective_timeout_factor = missing_timeout_factor or settings.missing_msg_timeout_factor

    try:
        result = run_analysis(
            can_db,
            parsed.frames,
            bitrate_bps=effective_bitrate,
            missing_timeout_factor=effective_timeout_factor,
            window_s=effective_window,
        )
    except TooManyWindowsError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from None
    result.skipped_lines = dict(parsed.skipped)
    summary = build_summary(result)

    run = AnalysisRun(
        name=name,
        dbc_id=dbc_id,
        log_filename=(log_file.filename or "log.txt")[:255],
        bitrate_bps=effective_bitrate,
        status="completed",
        total_frames=summary["total_frames"],
        skipped_lines=summary["skipped_lines"],
        duration_s=summary["duration_s"],
        avg_bus_load_pct=summary["avg_bus_load_pct"],
        finished_at=datetime.now(UTC),
    )
    db.add(run)
    db.flush()  # assign run.id before inserting children

    for start in range(0, len(result.frames), FRAME_BATCH):
        rows = [_frame_row(run.id, r) for r in result.frames[start : start + FRAME_BATCH]]
        db.add_all(rows)
        db.flush()
        for row in rows:
            db.expunge(row)  # already written; keeps memory flat for long logs

    for finding in result.findings:
        db.add(
            Finding(
                run_id=run.id,
                timestamp_s=finding.timestamp_s,
                severity=finding.severity,
                category=finding.category,
                can_id=finding.can_id,
                message_name=finding.message_name,
                signal_name=finding.signal_name,
                description=finding.description,
                details=finding.details,
            )
        )

    for sample in result.bus_load:
        db.add(
            BusLoadWindow(
                run_id=run.id,
                window_start_s=sample.window_start_s,
                window_end_s=sample.window_end_s,
                frame_count=sample.frame_count,
                bit_count=sample.bit_count,
                load_pct=sample.load_pct,
            )
        )

    db.commit()
    db.refresh(run)
    return run


@router.get("/{run_id}", response_model=AnalysisRunOut)
def get_run(run_id: int, db: Session = Depends(get_db)):
    return _get_run(db, run_id)


@router.get("/{run_id}/summary", response_model=RunSummaryOut)
def get_run_summary(run_id: int, db: Session = Depends(get_db)):
    run = _get_run(db, run_id)
    findings = db.scalars(select(Finding).where(Finding.run_id == run_id)).all()
    by_severity: dict[str, int] = {}
    by_category: dict[str, int] = {}
    for f in findings:
        by_severity[f.severity] = by_severity.get(f.severity, 0) + 1
        by_category[f.category] = by_category.get(f.category, 0) + 1
    peak = db.scalars(select(BusLoadWindow.load_pct).where(BusLoadWindow.run_id == run_id)).all()
    return RunSummaryOut(
        total_frames=run.total_frames,
        skipped_lines=run.skipped_lines,
        duration_s=run.duration_s,
        avg_bus_load_pct=run.avg_bus_load_pct,
        peak_bus_load_pct=max(peak, default=0.0),
        finding_count=len(findings),
        findings_by_severity=by_severity,
        findings_by_category=by_category,
    )
