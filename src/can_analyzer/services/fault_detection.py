"""Fault detection: DLC mismatches, unknown IDs, range violations, missing messages,
and rolling-counter / checksum sequence validation.

Rolling counter + checksum scheme
----------------------------------
Any DBC message that defines a signal literally named ``Counter`` (a 4-bit
value, 0-15, incrementing by one and wrapping at 16) and a signal named
``Checksum`` (a full byte) is treated as counter/checksum protected. This is
a generic scheme designed for this project -- it is not any real vehicle
manufacturer's proprietary algorithm:

    checksum_byte = 0xFF XOR (XOR of every other byte in the frame payload)

A frame fails checksum validation when the transmitted checksum byte does not
match that computation. A frame fails the counter check when its counter
value is not exactly one more than the previous frame of the same message,
modulo 16.

A log can hold several buses, and a gateway may repeat a message on more than one of them, so
counters and silence are tracked per interface.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field

from cantools.database.can import Database, Message

from can_analyzer.services.bus_load import BusLoadSample, average_load_pct, compute_bus_load
from can_analyzer.services.dbc_service import message_by_frame_id, message_cycle_time_ms
from can_analyzer.services.decode_service import DLC_MISMATCH, UNKNOWN_ID, decode_frame
from can_analyzer.services.log_parser import RawFrame

CHECKSUM_SEED = 0xFF

SEVERITY_INFO = "info"
SEVERITY_WARNING = "warning"
SEVERITY_CRITICAL = "critical"

CAT_DLC_MISMATCH = "dlc_mismatch"
CAT_UNKNOWN_ID = "unknown_id"
CAT_OUT_OF_RANGE = "out_of_range"
CAT_MISSING_MESSAGE = "missing_message"
CAT_COUNTER_BREAK = "counter_break"
CAT_CHECKSUM_FAIL = "checksum_fail"


@dataclass
class SignalRecord:
    name: str
    value: float
    unit: str


@dataclass
class FrameRecord:
    timestamp_s: float
    can_id: int
    dlc: int
    data_hex: str
    interface: str
    message_name: str | None
    decode_status: str
    is_extended: bool = False
    is_fd: bool = False
    signals: list[SignalRecord] = field(default_factory=list)


@dataclass
class FindingRecord:
    timestamp_s: float
    severity: str
    category: str
    description: str
    can_id: int | None = None
    message_name: str | None = None
    signal_name: str | None = None
    interface: str | None = None
    details: dict = field(default_factory=dict)


@dataclass
class AnalysisResult:
    frames: list[FrameRecord]
    findings: list[FindingRecord]
    bus_load: list[BusLoadSample]
    total_frames: int
    duration_s: float
    avg_bus_load_pct: float
    skipped_lines: dict[str, int] = field(default_factory=dict)


def compute_checksum(data: bytes, checksum_byte_idx: int, seed: int = CHECKSUM_SEED) -> int:
    value = seed
    for i, byte in enumerate(data):
        if i == checksum_byte_idx:
            continue
        value ^= byte
    return value & 0xFF


@dataclass
class _CounterChecksumConfig:
    counter_signal: str
    checksum_signal: str
    checksum_byte_idx: int


def _find_counter_checksum_config(message: Message) -> _CounterChecksumConfig | None:
    counter_sig = next((s for s in message.signals if s.name.lower() == "counter"), None)
    checksum_sig = next((s for s in message.signals if s.name.lower() == "checksum"), None)
    if counter_sig is None or checksum_sig is None:
        return None
    return _CounterChecksumConfig(
        counter_signal=counter_sig.name,
        checksum_signal=checksum_sig.name,
        checksum_byte_idx=checksum_sig.start // 8,
    )


def run_analysis(
    db: Database,
    frames: list[RawFrame],
    bitrate_bps: int,
    missing_timeout_factor: float = 3.0,
    window_s: float = 1.0,
    data_bitrate_bps: int | None = None,
    on_frame: Callable[[FrameRecord], None] | None = None,
    on_finding: Callable[[FindingRecord], None] | None = None,
) -> AnalysisResult:
    """Decode the frames, which must be in time order, and check them.

    on_frame receives each decoded frame and on_finding each finding, and the result then has
    none. That keeps memory flat for a long log, also if the DBC file does not belong to it.
    """
    # First, because it refuses a log with an absurd time span.
    bus_load = compute_bus_load(frames, bitrate_bps, window_s, data_bitrate_bps)
    frame_records: list[FrameRecord] = []
    keep = on_frame or frame_records.append
    findings: list[FindingRecord] = []
    report = on_finding or findings.append

    counter_checksum_configs: dict[str, _CounterChecksumConfig] = {}
    nominal_period_s: dict[str, float] = {}
    for message in db.messages:
        cfg = _find_counter_checksum_config(message)
        if cfg is not None:
            counter_checksum_configs[message.name] = cfg
        cycle_ms = message_cycle_time_ms(message)
        if cycle_ms:
            nominal_period_s[message.name] = cycle_ms / 1000.0

    last_seen_s: dict[tuple[str, str], float] = {}
    last_counter: dict[tuple[str, str], int] = {}

    for frame in frames:
        result = decode_frame(db, frame)
        record = FrameRecord(
            timestamp_s=frame.timestamp_s,
            can_id=frame.can_id,
            dlc=frame.dlc,
            data_hex=frame.data_hex,
            interface=frame.interface,
            message_name=result.message_name,
            decode_status=result.status,
            is_extended=frame.is_extended_id,
            is_fd=frame.fd,
            signals=[SignalRecord(name=s.name, value=s.value, unit=s.unit) for s in result.signals],
        )
        keep(record)

        if result.status == UNKNOWN_ID:
            report(
                FindingRecord(
                    timestamp_s=frame.timestamp_s,
                    severity=SEVERITY_INFO,
                    category=CAT_UNKNOWN_ID,
                    can_id=frame.can_id,
                    interface=frame.interface,
                    description=f"frame with CAN ID 0x{frame.can_id:X} is not defined in the DBC",
                    details={"dlc": frame.dlc, "data_hex": frame.data_hex},
                )
            )
            continue

        if result.status == DLC_MISMATCH:
            report(
                FindingRecord(
                    timestamp_s=frame.timestamp_s,
                    severity=SEVERITY_WARNING,
                    category=CAT_DLC_MISMATCH,
                    can_id=frame.can_id,
                    interface=frame.interface,
                    message_name=result.message_name,
                    description=(
                        f"{result.message_name} (0x{frame.can_id:X}) frame has DLC "
                        f"{frame.dlc}, expected {result.expected_dlc}"
                    ),
                    details={"actual_dlc": frame.dlc, "expected_dlc": result.expected_dlc},
                )
            )

        for sig in result.signals:
            if sig.out_of_range:
                report(
                    FindingRecord(
                        timestamp_s=frame.timestamp_s,
                        severity=SEVERITY_CRITICAL,
                        category=CAT_OUT_OF_RANGE,
                        can_id=frame.can_id,
                        interface=frame.interface,
                        message_name=result.message_name,
                        signal_name=sig.name,
                        description=(
                            f"{result.message_name}.{sig.name} = {sig.value:g}{sig.unit} is "
                            f"outside the DBC-defined range [{sig.minimum}, {sig.maximum}]"
                        ),
                        details={
                            "value": sig.value if math.isfinite(sig.value) else str(sig.value),
                            "minimum": sig.minimum,
                            "maximum": sig.maximum,
                        },
                    )
                )

        message_name = result.message_name
        assert message_name is not None  # status is decoded/dlc_mismatch here
        key = (frame.interface, message_name)

        cfg = counter_checksum_configs.get(message_name)
        if cfg is not None:
            signal_values = {s.name: s.value for s in result.signals}
            counter_val = signal_values.get(cfg.counter_signal)
            checksum_val = signal_values.get(cfg.checksum_signal)

            if counter_val is not None and math.isfinite(counter_val):
                counter_int = int(round(counter_val))
                prev = last_counter.get(key)
                if prev is not None and counter_int != (prev + 1) % 16:
                    report(
                        FindingRecord(
                            timestamp_s=frame.timestamp_s,
                            severity=SEVERITY_WARNING,
                            category=CAT_COUNTER_BREAK,
                            can_id=frame.can_id,
                            interface=frame.interface,
                            message_name=message_name,
                            signal_name=cfg.counter_signal,
                            description=(
                                f"{message_name} rolling counter jumped from {prev} to "
                                f"{counter_int} (expected {(prev + 1) % 16})"
                            ),
                            details={"previous": prev, "actual": counter_int},
                        )
                    )
                last_counter[key] = counter_int

            if (
                checksum_val is not None
                and math.isfinite(checksum_val)
                and len(frame.data) > cfg.checksum_byte_idx
            ):
                expected = compute_checksum(frame.data, cfg.checksum_byte_idx)
                actual = int(round(checksum_val))
                if actual != expected:
                    report(
                        FindingRecord(
                            timestamp_s=frame.timestamp_s,
                            severity=SEVERITY_CRITICAL,
                            category=CAT_CHECKSUM_FAIL,
                            can_id=frame.can_id,
                            interface=frame.interface,
                            message_name=message_name,
                            signal_name=cfg.checksum_signal,
                            description=(
                                f"{message_name} checksum 0x{actual:02X} does not match "
                                f"computed 0x{expected:02X}"
                            ),
                            details={"expected": expected, "actual": actual},
                        )
                    )

        period = nominal_period_s.get(message_name)
        if period is not None:
            timeout_s = period * missing_timeout_factor
            last = last_seen_s.get(key)
            if last is not None and (frame.timestamp_s - last) > timeout_s:
                gap = frame.timestamp_s - last
                report(
                    FindingRecord(
                        timestamp_s=frame.timestamp_s,
                        severity=SEVERITY_CRITICAL,
                        category=CAT_MISSING_MESSAGE,
                        can_id=frame.can_id,
                        interface=frame.interface,
                        message_name=message_name,
                        description=(
                            f"{message_name} (0x{frame.can_id:X}) went silent for {gap:.2f}s "
                            f"before this frame, exceeding the {timeout_s:.2f}s timeout "
                            f"({missing_timeout_factor:g} x {period:g}s nominal period)"
                        ),
                        details={"gap_s": gap, "timeout_s": timeout_s, "nominal_period_s": period},
                    )
                )

        last_seen_s[key] = frame.timestamp_s

    end_ts = frames[-1].timestamp_s if frames else 0.0
    for name, period in nominal_period_s.items():
        message = db.get_message_by_name(name)
        timeout_s = period * missing_timeout_factor
        seen = {bus: ts for (bus, seen_name), ts in last_seen_s.items() if seen_name == name}
        if not seen:
            report(
                FindingRecord(
                    timestamp_s=end_ts,
                    severity=SEVERITY_CRITICAL,
                    category=CAT_MISSING_MESSAGE,
                    can_id=message.frame_id,
                    message_name=name,
                    description=(
                        f"{name} (0x{message.frame_id:X}) expected every "
                        f"{period:g}s but never appeared in the log"
                    ),
                    details={"nominal_period_s": period},
                )
            )
            continue
        for bus, last in seen.items():
            gap = end_ts - last
            if gap > timeout_s:
                report(
                    FindingRecord(
                        timestamp_s=end_ts,
                        severity=SEVERITY_CRITICAL,
                        category=CAT_MISSING_MESSAGE,
                        can_id=message.frame_id,
                        interface=bus,
                        message_name=name,
                        description=(
                            f"{name} (0x{message.frame_id:X}) went silent for {gap:.2f}s, "
                            f"exceeding the {timeout_s:.2f}s timeout "
                            f"({missing_timeout_factor:g} x {period:g}s nominal period)"
                        ),
                        details={"gap_s": gap, "timeout_s": timeout_s, "nominal_period_s": period},
                    )
                )

    findings.sort(key=lambda f: f.timestamp_s)

    return AnalysisResult(
        frames=frame_records,
        findings=findings,
        bus_load=bus_load,
        total_frames=len(frames),
        duration_s=(end_ts - frames[0].timestamp_s) if frames else 0.0,
        avg_bus_load_pct=average_load_pct(bus_load),
    )


def get_message(db: Database, can_id: int) -> Message | None:
    return message_by_frame_id(db, can_id)
