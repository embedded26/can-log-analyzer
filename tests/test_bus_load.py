import pytest

from can_analyzer.services.bus_load import (
    TooManyWindowsError,
    average_load_by_interface,
    average_load_pct,
    compute_bus_load,
    frame_bits,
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


def _fd(length: int, **kwargs) -> RawFrame:
    return RawFrame(0.0, 0x100, length, bytes(length), fd=True, **kwargs)


@pytest.mark.parametrize(
    ("frame", "bits"),
    [
        (_fd(8, bit_rate_switch=True), (29, 64 + 33)),
        (_fd(16, bit_rate_switch=True), (29, 128 + 33)),
        (_fd(20, bit_rate_switch=True), (29, 160 + 38)),
        (_fd(64, bit_rate_switch=True, extended=True), (48, 512 + 38)),
        (_fd(64), (29 + 512 + 38, 0)),
    ],
)
def test_can_fd_frame_bits(frame, bits):
    assert frame_bits(frame) == bits


def test_data_phase_counts_at_the_data_bitrate():
    frame = _fd(64, bit_rate_switch=True)
    slow, fast = (
        compute_bus_load([frame], 500_000, data_bitrate_bps=rate)[0]
        for rate in (500_000, 2_000_000)
    )
    assert slow.load_pct == round(100 * 579 / 500_000, 4)
    assert fast.load_pct == round(100 * (29 / 500_000 + 550 / 2_000_000), 4)
    assert slow.bit_count == fast.bit_count == 579


def test_each_interface_is_a_bus_of_its_own():
    frames = [RawFrame(i / 10, 0x100, 8, bytes(8), f"can{i % 2}") for i in range(30)]
    samples = compute_bus_load(frames, bitrate_bps=10_000)
    assert [(s.interface, s.frame_count) for s in samples[:2]] == [("can0", 5), ("can1", 5)]
    loads = average_load_by_interface(samples)
    assert loads == {"can0": 5.55, "can1": 5.55}
    assert average_load_pct(samples) == 5.55  # not the sum of both
