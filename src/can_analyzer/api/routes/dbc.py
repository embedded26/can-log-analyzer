"""Upload and inspect DBC (CAN database) files."""

from fastapi import APIRouter, Depends, HTTPException, UploadFile, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from can_analyzer.db.models import DbcFile
from can_analyzer.db.session import get_db
from can_analyzer.schemas import DbcDetailOut, DbcOut, MessageCatalogOut
from can_analyzer.services.dbc_service import DbcParseError, describe_messages, load_dbc

router = APIRouter(prefix="/api/v1/dbc", tags=["dbc"])


@router.get("", response_model=list[DbcOut])
def list_dbc_files(db: Session = Depends(get_db)):
    return db.scalars(select(DbcFile).order_by(DbcFile.id)).all()


@router.post("", response_model=DbcOut, status_code=status.HTTP_201_CREATED)
async def upload_dbc(file: UploadFile, db: Session = Depends(get_db)):
    raw = await file.read()
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "DBC file must be UTF-8 text") from None

    try:
        parsed = load_dbc(text)
    except DbcParseError as exc:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(exc)) from None

    record = DbcFile(
        name=file.filename or "uploaded.dbc",
        filename=file.filename or "uploaded.dbc",
        content=text,
        message_count=len(parsed.messages),
    )
    db.add(record)
    db.commit()
    db.refresh(record)
    return record


def _get_dbc(db: Session, dbc_id: int) -> DbcFile:
    record = db.get(DbcFile, dbc_id)
    if record is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "DBC file not found")
    return record


@router.get("/{dbc_id}", response_model=DbcDetailOut)
def get_dbc_file(dbc_id: int, db: Session = Depends(get_db)):
    record = _get_dbc(db, dbc_id)
    parsed = load_dbc(record.content)
    return DbcDetailOut(
        id=record.id,
        name=record.name,
        filename=record.filename,
        message_count=record.message_count,
        uploaded_at=record.uploaded_at,
        messages=[MessageCatalogOut.model_validate(m) for m in describe_messages(parsed)],
    )
