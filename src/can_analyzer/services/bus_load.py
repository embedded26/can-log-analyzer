"""Bus-load (percentage utilisation) estimation for a decoded CAN log.

Bit-cost model
--------------
Each classic CAN frame costs a fixed protocol overhead plus 8 bits per data
byte. Bit stuffing is not simulated (it is data-dependent and typically adds
0-20% on top of this nominal figure), so the reported load is a conservative,
repeatable estimate rather than an exact oscilloscope-measured figure -- which
is standard practice for offline log analysis tools.

    standard (11-bit ID) frame overhead = 47 bits
        SOF(1) + ID(11) + RTR(1) + IDE(1) + r0(1) + DLC(4) + CRC(15)
        + CRC delimiter(1) + ACK slot(1) + ACK delimiter(1) + EOF(7) + IFS(3)

    extended (29-bit ID) frame overhead = 67 bits
        SOF(1) + ID_A(11) + SRR(1) + IDE(1) + ID_B(18) + RTR(1) + r1(1) + r0(1)
        + DLC(4) + CRC(15) + CRC delimiter(1) + ACK slot(1) + ACK delimiter(1)
        + EOF(7) + IFS(3)

A CAN FD frame is counted in two parts, because its data phase can run at a higher bit rate
(bit rate switch). Its CRC has fixed stuff bits, which are part of the format and counted:

    at the nominal rate = 29 bits, or 48 with a 29-bit ID
        SOF(1) + ID(11) + RRS(1) + IDE(1) + FDF(1) + res(1) + BRS(1) + ACK slot(1)
        + ACK delimiter(1) + EOF(7) + IFS(3); a 29-bit ID adds SRR(1) + ID_B(18)

    at the data rate = 8 bits per data byte + 33 bits up to 16 data bytes, or 38 above
        ESI(1) + DLC(4) + stuff count(4) + CRC(17 or 21) + fixed stuff bits(6 or 7)
        + CRC delimiter(1)

Each interface in a log is a bus of its own, with its own load.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from can_analyzer.services.log_parser import RawFrame

STD_OVERHEAD_BITS = 47
EXT_OVERHEAD_BITS = 67
FD_STD_NOMINAL_BITS = 29
FD_EXT_NOMINAL_BITS = 48
FD_SHORT_CRC_BITS = 33
FD_LONG_CRC_BITS = 38
FD_SHORT_CRC_MAX_BYTES = 16

# Each window becomes a row. This allows 11 days at the default 1 s, and stops a tiny window
# or one wrong timestamp from asking for billions of them.
MAX_WINDOWS = 1_000_000
MIN_WINDOW_S = 0.001  # a single frame at 125 kbit/s takes about as long


class TooManyWindowsError(ValueError):
    """The log's time span needs more bus-load windows than MAX_WINDOWS."""


def frame_bits(frame: RawFrame) -> tuple[int, int]:
    """Bits sent at the nominal bit rate, and bits sent at the data bit rate."""
    if not frame.fd:
        overhead = EXT_OVERHEAD_BITS if frame.is_extended_id else STD_OVERHEAD_BITS
        return overhead + frame.dlc * 8, 0
    nominal = FD_EXT_NOMINAL_BITS if frame.is_extended_id else FD_STD_NOMINAL_BITS
    data = frame.dlc * 8 + (
        FD_SHORT_CRC_BITS if frame.dlc <= FD_SHORT_CRC_MAX_BYTES else FD_LONG_CRC_BITS
    )
    return (nominal, data) if frame.bit_rate_switch else (nominal + data, 0)


@dataclass(frozen=True)
class BusLoadSample:
    window_start_s: float
    window_end_s: float
    frame_count: int
    bit_count: int
    load_pct: float
    interface: str = "can0"


def compute_bus_load(
    frames: list[RawFrame],
    bitrate_bps: int,
    window_s: float = 1.0,
    data_bitrate_bps: int | None = None,
) -> list[BusLoadSample]:
    """Bucket the frames of each bus into fixed time windows and compute the load of each."""
    if not frames:
        return []
    start_ts = frames[0].timestamp_s
    end_ts = frames[-1].timestamp_s
    interfaces = sorted({frame.interface for frame in frames})
    if (end_ts - start_ts) / window_s * len(interfaces) >= MAX_WINDOWS:
        raise TooManyWindowsError(
            f"the log spans {end_ts - start_ts:.0f} s on {len(interfaces)} bus(es), which needs "
            f"more than {MAX_WINDOWS} bus-load windows of {window_s:g} s; use a larger window "
            "or check the timestamps"
        )
    n_windows = int((end_ts - start_ts) // window_s) + 1

    # Per bus and window: frames, nominal-rate bits, data-rate bits
    totals = {name: [[0, 0, 0] for _ in range(n_windows)] for name in interfaces}
    for frame in frames:
        idx = min(int((frame.timestamp_s - start_ts) // window_s), n_windows - 1)
        nominal, data = frame_bits(frame)
        window = totals[frame.interface][idx]
        window[0] += 1
        window[1] += nominal
        window[2] += data

    data_rate_ratio = bitrate_bps / (data_bitrate_bps or bitrate_bps)
    capacity_bits = bitrate_bps * window_s
    return [
        BusLoadSample(
            window_start_s=start_ts + idx * window_s,
            window_end_s=start_ts + (idx + 1) * window_s,
            frame_count=count,
            bit_count=nominal + data,
            load_pct=round(100.0 * (nominal + data * data_rate_ratio) / capacity_bits, 4),
            interface=name,
        )
        for idx in range(n_windows)
        for name in interfaces
        for count, nominal, data in [totals[name][idx]]
    ]


def average_load_by_interface(samples: list[BusLoadSample]) -> dict[str, float]:
    loads: dict[str, list[float]] = defaultdict(list)
    for sample in samples:
        loads[sample.interface].append(sample.load_pct)
    return {name: round(sum(values) / len(values), 4) for name, values in loads.items()}


def average_load_pct(samples: list[BusLoadSample]) -> float:
    """The average load of the busiest bus."""
    return max(average_load_by_interface(samples).values(), default=0.0)
