"""Decode a single raw CAN frame against a loaded DBC database."""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from cantools.database.can import Database

from can_analyzer.services.dbc_service import message_by_frame_id
from can_analyzer.services.log_parser import RawFrame, fd_length

DECODED = "decoded"
UNKNOWN_ID = "unknown_id"
DLC_MISMATCH = "dlc_mismatch"


@dataclass
class DecodedSignal:
    name: str
    value: float
    unit: str
    minimum: float | None
    maximum: float | None

    @property
    def out_of_range(self) -> bool:
        if not math.isfinite(self.value):  # a floating-point signal can hold NaN or infinity
            return True
        if self.minimum is not None and self.value < self.minimum:
            return True
        return self.maximum is not None and self.value > self.maximum


@dataclass
class DecodeResult:
    status: str
    message_name: str | None = None
    expected_dlc: int | None = None
    signals: list[DecodedSignal] = field(default_factory=list)


def decode_frame(db: Database, frame: RawFrame) -> DecodeResult:
    message = message_by_frame_id(db, frame.can_id, frame.is_extended_id)
    if message is None:
        return DecodeResult(status=UNKNOWN_ID)

    # CAN FD has no 9-byte frame, for example, so such a message is sent padded to 12 bytes.
    expected_dlc = fd_length(message.length) if frame.fd else message.length
    status = DECODED if frame.dlc == expected_dlc else DLC_MISMATCH
    signals: list[DecodedSignal] = []
    try:
        decoded = message.decode(
            frame.data, decode_choices=False, allow_truncated=True, allow_excess=True
        )
    except Exception:
        decoded = {}
    if not isinstance(decoded, dict):  # container messages decode to a list
        decoded = {}

    signal_defs = {sig.name: sig for sig in message.signals}
    for name, value in decoded.items():
        if not isinstance(value, (int, float)):
            continue
        sig_def = signal_defs.get(name)
        signals.append(
            DecodedSignal(
                name=name,
                value=float(value),
                unit=(sig_def.unit or "") if sig_def else "",
                minimum=sig_def.minimum if sig_def else None,
                maximum=sig_def.maximum if sig_def else None,
            )
        )

    return DecodeResult(
        status=status,
        message_name=message.name,
        expected_dlc=expected_dlc,
        signals=signals,
    )
