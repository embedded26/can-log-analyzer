"""Bus-load (% utilisation) time-series for an analysis run."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from can_analyzer.db.models import AnalysisRun, BusLoadWindow
from can_analyzer.db.session import get_db
from can_analyzer.schemas import BusLoadSampleOut

router = APIRouter(prefix="/api/v1/runs/{run_id}/bus-load", tags=["bus-load"])


@router.get("", response_model=list[BusLoadSampleOut])
def get_bus_load(run_id: int, db: Session = Depends(get_db)):
    if db.get(AnalysisRun, run_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "analysis run not found")

    stmt = (
        select(BusLoadWindow)
        .where(BusLoadWindow.run_id == run_id)
        .order_by(BusLoadWindow.window_start_s, BusLoadWindow.interface)
    )
    return db.scalars(stmt).all()
