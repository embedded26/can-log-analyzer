"""List fault-detection findings for an analysis run."""

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from can_analyzer.db.models import AnalysisRun, Finding
from can_analyzer.db.session import get_db
from can_analyzer.schemas import FindingOut

router = APIRouter(prefix="/api/v1/runs/{run_id}/findings", tags=["findings"])


@router.get("", response_model=list[FindingOut])
def list_findings(
    run_id: int,
    severity: str | None = Query(None),
    category: str | None = Query(None),
    can_id: int | None = Query(None),
    limit: int = Query(200, ge=1, le=2000),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    if db.get(AnalysisRun, run_id) is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "analysis run not found")

    stmt = select(Finding).where(Finding.run_id == run_id).order_by(Finding.timestamp_s, Finding.id)
    if severity is not None:
        stmt = stmt.where(Finding.severity == severity)
    if category is not None:
        stmt = stmt.where(Finding.category == category)
    if can_id is not None:
        stmt = stmt.where(Finding.can_id == can_id)
    stmt = stmt.offset(offset).limit(limit)

    return db.scalars(stmt).all()
