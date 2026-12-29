"""List decoded frames (messages) and their signal values for an analysis run."""

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from can_analyzer.db.models import AnalysisRun, Frame
from can_analyzer.db.session import get_db
from can_analyzer.schemas import FrameOut, SignalValueOut

router = APIRouter(prefix="/api/v1/runs/{run_id}/messages", tags=["messages"])


@router.get("", response_model=list[FrameOut])
def list_messages(
    run_id: int,
    can_id: int | None = Query(None, description="filter by raw CAN arbitration ID"),
    message_name: str | None = Query(None),
    decode_status: str | None = Query(None),
    limit: int = Query(100, ge=1, le=1000),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    if db.get(AnalysisRun, run_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "analysis run not found")

    stmt = (
        select(Frame)
        .where(Frame.run_id == run_id)
        .options(selectinload(Frame.signals))
        .order_by(Frame.timestamp_s, Frame.id)
    )
    if can_id is not None:
        stmt = stmt.where(Frame.can_id == can_id)
    if message_name is not None:
        stmt = stmt.where(Frame.message_name == message_name)
    if decode_status is not None:
        stmt = stmt.where(Frame.decode_status == decode_status)
    stmt = stmt.offset(offset).limit(limit)

    frames = db.scalars(stmt).all()
    return [
        FrameOut(
            id=f.id,
            timestamp_s=f.timestamp_s,
            can_id=f.can_id,
            dlc=f.dlc,
            data_hex=f.data_hex,
            interface=f.interface,
            is_extended=f.is_extended,
            is_fd=f.is_fd,
            message_name=f.message_name,
            decode_status=f.decode_status,
            signals=[
                SignalValueOut(
                    name=s.signal_name,
                    value=s.value,
                    unit=s.unit,
                )
                for s in f.signals
            ],
        )
        for f in frames
    ]
