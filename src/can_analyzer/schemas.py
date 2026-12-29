"""Pydantic request/response schemas for the API."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict


class SignalCatalogOut(BaseModel):
    name: str
    unit: str
    minimum: float | None
    maximum: float | None


class MessageCatalogOut(BaseModel):
    can_id: int
    name: str
    dlc: int
    cycle_time_ms: float | None
    is_extended_id: bool
    signals: list[SignalCatalogOut]


class DbcOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    filename: str
    message_count: int
    uploaded_at: datetime


class DbcDetailOut(DbcOut):
    messages: list[MessageCatalogOut]


class AnalysisRunOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    dbc_id: int
    log_filename: str
    bitrate_bps: int
    status: str
    total_frames: int
    skipped_lines: dict[str, int]
    duration_s: float
    avg_bus_load_pct: float
    data_bitrate_bps: int
    error: str | None
    created_at: datetime
    finished_at: datetime | None


class RunSummaryOut(BaseModel):
    status: str
    total_frames: int
    skipped_lines: dict[str, int]
    duration_s: float
    avg_bus_load_pct: float
    peak_bus_load_pct: float
    finding_count: int
    findings_by_severity: dict[str, int]
    findings_by_category: dict[str, int]


class SignalValueOut(BaseModel):
    name: str
    value: float | None  # null if the frame held NaN or infinity
    unit: str


class FrameOut(BaseModel):
    id: int
    timestamp_s: float
    can_id: int
    dlc: int
    data_hex: str
    interface: str
    is_extended: bool
    is_fd: bool
    message_name: str | None
    decode_status: str
    signals: list[SignalValueOut]


class FindingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    timestamp_s: float
    severity: str
    category: str
    can_id: int | None
    message_name: str | None
    signal_name: str | None
    interface: str | None
    description: str
    details: dict


class BusLoadSampleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    interface: str
    window_start_s: float
    window_end_s: float
    frame_count: int
    bit_count: int
    load_pct: float
