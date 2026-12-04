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
"""

from __future__ import annotations

from dataclasses import dataclass

from can_analyzer.services.log_parser import RawFrame

STD_ID_LIMIT = 0x7FF
STD_OVERHEAD_BITS = 47
EXT_OVERHEAD_BITS = 67


def frame_bit_count(can_id: int, dlc: int) -> int:
    overhead = STD_OVERHEAD_BITS if can_id <= STD_ID_LIMIT else EXT_OVERHEAD_BITS
    return overhead + dlc * 8


@dataclass(frozen=True)
class BusLoadSample:
    window_start_s: float
    window_end_s: float
    frame_count: int
    bit_count: int
    load_pct: float


def compute_bus_load(
    frames: list[RawFrame], bitrate_bps: int, window_s: float = 1.0
) -> list[BusLoadSample]:
    """Bucket frames into fixed-size time windows and compute %-utilisation per window."""
    if not frames:
        return []
    start_ts = frames[0].timestamp_s
    end_ts = frames[-1].timestamp_s
    n_windows = int((end_ts - start_ts) // window_s) + 1

    bit_counts = [0] * n_windows
    frame_counts = [0] * n_windows
    for frame in frames:
        idx = min(int((frame.timestamp_s - start_ts) // window_s), n_windows - 1)
        bit_counts[idx] += frame_bit_count(frame.can_id, frame.dlc)
        frame_counts[idx] += 1

    capacity_bits = bitrate_bps * window_s
    samples = []
    for idx in range(n_windows):
        window_start = start_ts + idx * window_s
        samples.append(
            BusLoadSample(
                window_start_s=window_start,
                window_end_s=window_start + window_s,
                frame_count=frame_counts[idx],
                bit_count=bit_counts[idx],
                load_pct=round(100.0 * bit_counts[idx] / capacity_bits, 4)
                if capacity_bits
                else 0.0,
            )
        )
    return samples


def average_load_pct(samples: list[BusLoadSample]) -> float:
    if not samples:
        return 0.0
    return round(sum(s.load_pct for s in samples) / len(samples), 4)
