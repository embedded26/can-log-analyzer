"""Parsers for CAN bus log formats: candump/SocketCAN text logs and a simple CSV format.

Supported formats
------------------
candump (SocketCAN ``candump -L`` style)::

    (1699999999.123456) can0 100#DEADBEEF01234567
    (1699999999.123789) can0 101##1DEADBEEF0123456789ABCDEF

The second line is a CAN FD frame: "##", one digit of flags, then up to 64 data bytes.

CSV (header optional, column names are case-insensitive)::

    timestamp,id,dlc,data_hex
    1699999999.123456,0x100,8,DEADBEEF01234567

A CSV row has no flags, so it counts as CAN FD if it holds more than 8 data bytes, and
whether its bit rate was switched is unknown.

Real captures mix data frames with remote and error frames, and are sometimes cut off in the
middle of a line. Such lines are skipped and counted by reason, so one of them does not cost
the user the whole log and none disappears silently.
"""

from __future__ import annotations

import csv
import io
import math
import re
import sys
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field

# Everything after the "#" is checked separately, to tell unsupported frames from garbage.
# "candump -x" adds the direction (R or T) at the end of the line.
_CANDUMP_RE = re.compile(
    r"^\((?P<ts>\d+\.\d+)\)\s+(?P<iface>\S{1,32})\s+(?P<id>[0-9A-Fa-f]{1,8})#(?P<payload>\S*)"
    r"(?:\s+[RT])?$"
)
_HEX_BYTES_RE = re.compile(r"^(?:[0-9A-Fa-f]{2})*$")

MAX_DATA_BYTES = 8
FD_LENGTHS = (0, 1, 2, 3, 4, 5, 6, 7, 8, 12, 16, 20, 24, 32, 48, 64)  # index is the DLC code
FD_FLAG_BRS = 0x1  # the data phase was sent at the higher bit rate
STD_ID_LIMIT = 0x7FF
EXT_ID_LIMIT = 0x1FFF_FFFF
ERROR_FRAME_FLAG = 0x2000_0000  # SocketCAN sets this bit in the ID of error frames

SKIP_REMOTE = "remote"
SKIP_ERROR_FRAME = "error_frame"
SKIP_MALFORMED = "malformed"


class LogParseError(ValueError):
    """Raised when a log file cannot be parsed in any supported format."""


class SkippedLine(LogParseError):
    """A single line that does not hold a CAN data frame."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason


@dataclass(frozen=True, slots=True)
class RawFrame:
    """A single CAN frame as read from a log, before DBC decoding."""

    timestamp_s: float
    can_id: int
    dlc: int  # length in bytes, not the 4-bit code that CAN FD uses above 8
    data: bytes
    interface: str = "can0"
    extended: bool = False  # written as a 29-bit ID, even if its value would fit in 11 bits
    fd: bool = False
    bit_rate_switch: bool = False

    @property
    def data_hex(self) -> str:
        return self.data.hex().upper()

    @property
    def is_extended_id(self) -> bool:
        return self.extended or self.can_id > STD_ID_LIMIT


@dataclass
class ParsedLog:
    """Frames sorted by timestamp, and how many lines were skipped for which reason."""

    frames: list[RawFrame]
    skipped: Counter[str] = field(default_factory=Counter)


def _check_id(can_id: int, line: str) -> None:
    if can_id & ERROR_FRAME_FLAG:
        raise SkippedLine(SKIP_ERROR_FRAME, f"error frame: {line!r}")
    if can_id > EXT_ID_LIMIT:
        raise SkippedLine(SKIP_MALFORMED, f"CAN ID is longer than 29 bits: {line!r}")


def _parse_data(raw: str, line: str) -> bytes:
    if not _HEX_BYTES_RE.match(raw):
        raise SkippedLine(SKIP_MALFORMED, f"data is not whole hexadecimal bytes: {line!r}")
    return bytes.fromhex(raw)


def fd_length(length: int) -> int:
    """The shortest CAN FD frame that holds this many bytes. The rest is padding."""
    return next((n for n in FD_LENGTHS if n >= length), length)


def parse_candump_line(line: str) -> RawFrame | None:
    line = line.strip()
    if not line:
        return None
    match = _CANDUMP_RE.match(line)
    if not match:
        raise SkippedLine(SKIP_MALFORMED, f"unrecognised candump line: {line!r}")
    payload = match.group("payload")
    can_id = int(match.group("id"), 16)
    _check_id(can_id, line)
    if payload[:1] in ("R", "r"):
        raise SkippedLine(SKIP_REMOTE, f"remote frame: {line!r}")
    fd, flags = payload.startswith("#"), 0
    if fd:
        try:
            flags = int(payload[1:2], 16)
        except ValueError:
            raise SkippedLine(SKIP_MALFORMED, f"CAN FD frame without flags: {line!r}") from None
        payload = payload[2:]
    data = _parse_data(payload, line)
    if fd and len(data) not in FD_LENGTHS:
        raise SkippedLine(SKIP_MALFORMED, f"{len(data)} bytes is no CAN FD length: {line!r}")
    if not fd and len(data) > MAX_DATA_BYTES:
        raise SkippedLine(SKIP_MALFORMED, f"more than {MAX_DATA_BYTES} data bytes: {line!r}")
    timestamp_s = float(match.group("ts"))
    if not math.isfinite(timestamp_s):
        raise SkippedLine(SKIP_MALFORMED, f"value out of range: {line!r}")
    return RawFrame(
        timestamp_s=timestamp_s,
        can_id=can_id,
        dlc=len(data),
        data=data,
        interface=sys.intern(match.group("iface")),
        extended=len(match.group("id")) == 8,  # candump pads IDs to 3 or 8 digits
        fd=fd,
        bit_rate_switch=bool(flags & FD_FLAG_BRS),
    )


def _parse_can_id(raw: str) -> int:
    """CAN IDs in CSV logs are always hex, with or without a 0x prefix."""
    raw = raw.strip()
    raw = raw[2:] if raw.lower().startswith("0x") else raw
    return int(raw, 16)


def parse_csv_line(line: str) -> RawFrame | None:
    if not line.strip():
        return None
    try:
        row = next(csv.reader([line]))
        if not row[0].strip():
            return None
        if len(row) < 4:
            raise SkippedLine(
                SKIP_MALFORMED, f"CSV row needs 4 columns (timestamp,id,dlc,data_hex): {row!r}"
            )
        timestamp_s, can_id, dlc = float(row[0]), _parse_can_id(row[1]), int(row[2])
    except SkippedLine:
        raise
    except (csv.Error, ValueError) as exc:
        raise SkippedLine(SKIP_MALFORMED, f"invalid CSV row {line!r}: {exc}") from None
    if not math.isfinite(timestamp_s) or can_id < 0 or dlc < 0:
        raise SkippedLine(SKIP_MALFORMED, f"value out of range: {line!r}")
    _check_id(can_id, line)
    data = _parse_data(row[3].strip(), line)
    fd = len(data) > MAX_DATA_BYTES
    if fd or dlc > MAX_DATA_BYTES:
        # Tools write either the length in bytes or the 4-bit code for it.
        code = FD_LENGTHS[dlc] if dlc < len(FD_LENGTHS) else None
        if len(data) not in FD_LENGTHS or len(data) not in (dlc, code):
            raise SkippedLine(SKIP_MALFORMED, f"DLC and data do not match: {line!r}")
        dlc = len(data)
    return RawFrame(timestamp_s=timestamp_s, can_id=can_id, dlc=dlc, data=data, fd=fd)


def detect_format(text: str) -> str:
    """A log is candump if any line has that shape, so a damaged first line does not matter."""
    empty = True
    for line in io.StringIO(text, newline=None):
        line = line.strip()
        if not line:
            continue
        if _CANDUMP_RE.match(line):
            return "candump"
        empty = False
    if empty:
        raise LogParseError("log file is empty")
    return "csv"


def parse_log(text: str, fmt: str = "auto") -> ParsedLog:
    """Parse a whole log file. Raises LogParseError if it holds no usable frame at all."""
    if fmt == "auto":
        fmt = detect_format(text)
    lines = io.StringIO(text, newline=None)  # does not hold a second copy of a large log
    parse_line: Callable[[str], RawFrame | None]
    if fmt == "candump":
        parse_line = parse_candump_line
    elif fmt == "csv":
        parse_line = parse_csv_line
        first = next((line for line in lines if line.strip()), "")
        if not first.strip()[:1].isalpha():  # no header
            lines.seek(0)
    else:
        raise LogParseError(f"unknown log format: {fmt}")

    parsed = ParsedLog(frames=[])
    first_problem: SkippedLine | None = None
    for line in lines:
        try:
            frame = parse_line(line)
        except SkippedLine as exc:
            parsed.skipped[exc.reason] += 1
            first_problem = first_problem or exc
            continue
        if frame is not None:
            parsed.frames.append(frame)
    if not parsed.frames:
        if first_problem is not None:
            raise LogParseError(f"no CAN data frame found; first problem: {first_problem}")
        raise LogParseError("log file contains no frames")
    parsed.frames.sort(key=lambda f: f.timestamp_s)
    return parsed
