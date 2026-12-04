"""Parsers for CAN bus log formats: candump/SocketCAN text logs and a simple CSV format.

Supported formats
------------------
candump (SocketCAN ``candump -L`` style)::

    (1699999999.123456) can0 100#DEADBEEF01234567

CSV (header optional, column names are case-insensitive)::

    timestamp,id,dlc,data_hex
    1699999999.123456,0x100,8,DEADBEEF01234567
"""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Iterator
from dataclasses import dataclass

_CANDUMP_RE = re.compile(
    r"^\((?P<ts>\d+\.\d+)\)\s+(?P<iface>\S+)\s+(?P<id>[0-9A-Fa-f]+)#(?P<data>[0-9A-Fa-f]*)\s*$"
)


class LogParseError(ValueError):
    """Raised when a log file cannot be parsed in any supported format."""


@dataclass(frozen=True)
class RawFrame:
    """A single CAN frame as read from a log, before DBC decoding."""

    timestamp_s: float
    can_id: int
    dlc: int
    data: bytes
    interface: str = "can0"

    @property
    def data_hex(self) -> str:
        return self.data.hex().upper()


def parse_candump_line(line: str) -> RawFrame | None:
    line = line.strip()
    if not line:
        return None
    match = _CANDUMP_RE.match(line)
    if not match:
        raise LogParseError(f"unrecognised candump line: {line!r}")
    data_hex = match.group("data")
    data = bytes.fromhex(data_hex) if data_hex else b""
    return RawFrame(
        timestamp_s=float(match.group("ts")),
        can_id=int(match.group("id"), 16),
        dlc=len(data),
        data=data,
        interface=match.group("iface"),
    )


def parse_candump(text: str) -> Iterator[RawFrame]:
    for line in text.splitlines():
        frame = parse_candump_line(line)
        if frame is not None:
            yield frame


def _parse_can_id(raw: str) -> int:
    """CAN IDs in CSV logs are always hex, with or without a 0x prefix."""
    raw = raw.strip()
    raw = raw[2:] if raw.lower().startswith("0x") else raw
    return int(raw, 16)


def parse_csv(text: str) -> Iterator[RawFrame]:
    sample = text.lstrip()
    has_header = sample[:1].isalpha() if sample else False
    reader = csv.reader(io.StringIO(text))
    rows = list(reader)
    if not rows:
        return
    start = 0
    if has_header:
        start = 1
    for row in rows[start:]:
        if not row or not row[0].strip():
            continue
        if len(row) < 4:
            raise LogParseError(f"CSV row needs 4 columns (timestamp,id,dlc,data_hex): {row!r}")
        ts_raw, id_raw, dlc_raw, data_raw = row[0], row[1], row[2], row[3]
        data = bytes.fromhex(data_raw.strip()) if data_raw.strip() else b""
        yield RawFrame(
            timestamp_s=float(ts_raw),
            can_id=_parse_can_id(id_raw),
            dlc=int(dlc_raw),
            data=data,
        )


def detect_format(text: str) -> str:
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        if _CANDUMP_RE.match(line):
            return "candump"
        return "csv"
    raise LogParseError("log file is empty")


def parse_log(text: str, fmt: str = "auto") -> list[RawFrame]:
    """Parse a whole log file, returning frames sorted by timestamp."""
    if fmt == "auto":
        fmt = detect_format(text)
    if fmt == "candump":
        frames = list(parse_candump(text))
    elif fmt == "csv":
        frames = list(parse_csv(text))
    else:
        raise LogParseError(f"unknown log format: {fmt}")
    return sorted(frames, key=lambda f: f.timestamp_s)
