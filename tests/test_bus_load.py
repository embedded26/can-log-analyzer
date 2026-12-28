import pytest

from can_analyzer.services.bus_load import (
    TooManyWindowsError,
    average_load_pct,
    compute_bus_load,
)
from can_analyzer.services.log_parser import RawFrame


def test_compute_bus_load_single_window():
    frames = [
        RawFrame(timestamp_s=0.0, can_id=0x100, dlc=8, data=bytes(8)),
        RawFrame(timestamp_s=0.5, can_id=0x100, dlc=8, data=bytes(8)),
    ]
    samples = compute_bus_load(frames, bitrate_bps=500_000, window_s=1.0)
    assert len(samples) == 1
    assert samples[0].frame_count == 2
    expected_bits = 2 * (47 + 64)
    assert samples[0].bit_count == expected_bits
    assert samples[0].load_pct > 0


def test_compute_bus_load_empty():
    assert compute_bus_load([], bitrate_bps=500_000) == []


def test_average_load_pct():
    frames = [RawFrame(timestamp_s=float(i), can_id=0x100, dlc=8, data=bytes(8)) for i in range(3)]
    samples = compute_bus_load(frames, bitrate_bps=500_000, window_s=1.0)
    avg = average_load_pct(samples)
    assert avg >= 0
    assert avg == round(sum(s.load_pct for s in samples) / len(samples), 4)


def test_absurd_time_span_is_refused_instead_of_filling_memory():
    frames = [
        RawFrame(timestamp_s=0.0, can_id=0x100, dlc=0, data=b""),
        RawFrame(timestamp_s=1.7e9, can_id=0x100, dlc=0, data=b""),
    ]
    with pytest.raises(TooManyWindowsError, match="larger window"):
        compute_bus_load(frames, bitrate_bps=500_000, window_s=1.0)
