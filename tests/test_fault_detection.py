from can_analyzer.services.bus_load import frame_bits
from can_analyzer.services.dbc_service import load_dbc
from can_analyzer.services.fault_detection import (
    CAT_CHECKSUM_FAIL,
    CAT_COUNTER_BREAK,
    CAT_DLC_MISMATCH,
    CAT_MISSING_MESSAGE,
    CAT_OUT_OF_RANGE,
    CAT_UNKNOWN_ID,
    compute_checksum,
    run_analysis,
)
from can_analyzer.services.log_parser import RawFrame


def test_synthetic_log_trips_every_fault_category(sample_dbc_text, sample_frames):
    db = load_dbc(sample_dbc_text)
    result = run_analysis(db, sample_frames, bitrate_bps=500_000, missing_timeout_factor=3.0)

    categories = {f.category for f in result.findings}
    assert CAT_DLC_MISMATCH in categories
    assert CAT_OUT_OF_RANGE in categories
    assert CAT_UNKNOWN_ID in categories
    assert CAT_COUNTER_BREAK in categories
    assert CAT_CHECKSUM_FAIL in categories

    assert result.total_frames == len(sample_frames)
    assert result.duration_s > 0
    assert 0 < result.avg_bus_load_pct < 100


def test_missing_message_detected_for_long_gap(sample_dbc_text):
    db = load_dbc(sample_dbc_text)
    from can_analyzer.services.log_parser import RawFrame

    battery = db.get_message_by_name("BATTERY_STATUS")
    data = battery.encode({"BatteryVoltage": 12.6, "BatteryCurrent": -1.0})
    frames = [
        RawFrame(timestamp_s=0.0, can_id=battery.frame_id, dlc=len(data), data=data),
        # nominal period is 0.5s; silence of 5s should trip the 3x timeout.
        RawFrame(timestamp_s=5.0, can_id=battery.frame_id, dlc=len(data), data=data),
    ]
    result = run_analysis(db, frames, bitrate_bps=500_000, missing_timeout_factor=3.0)
    missing = [
        f
        for f in result.findings
        if f.category == CAT_MISSING_MESSAGE and f.message_name == "BATTERY_STATUS"
    ]
    assert len(missing) == 1
    assert missing[0].timestamp_s == 5.0


def test_message_never_seen_is_reported_missing(sample_dbc_text):
    db = load_dbc(sample_dbc_text)
    from can_analyzer.services.log_parser import RawFrame

    engine = db.get_message_by_name("ENGINE_DATA")
    data = engine.encode({"EngineRPM": 1000.0, "CoolantTemp": 80.0, "ThrottlePosition": 10.0})
    frames = [RawFrame(timestamp_s=0.0, can_id=engine.frame_id, dlc=len(data), data=data)]

    result = run_analysis(db, frames, bitrate_bps=500_000)
    missing_names = {f.message_name for f in result.findings if f.category == CAT_MISSING_MESSAGE}
    # every other periodic message in the DBC was never observed
    assert "BATTERY_STATUS" in missing_names
    assert "VEHICLE_SPEED" in missing_names


def test_compute_checksum_is_order_independent_of_checksum_byte():
    data = bytes([0x01, 0x02, 0x00])
    checksum = compute_checksum(data, checksum_byte_idx=2)
    rebuilt = bytes([0x01, 0x02, checksum])
    assert compute_checksum(rebuilt, checksum_byte_idx=2) == checksum


def test_frame_bits_standard_vs_extended():
    std = frame_bits(RawFrame(0.0, can_id=0x100, dlc=8, data=bytes(8)))
    ext = frame_bits(RawFrame(0.0, can_id=0x1FFFFFFF, dlc=8, data=bytes(8)))
    assert std == (47 + 64, 0)
    assert ext == (67 + 64, 0)


def test_same_message_on_two_buses_is_followed_separately(sample_dbc_text):
    db = load_dbc(sample_dbc_text)
    message = db.get_message_by_name("SAFETY_STATUS")
    period = message.cycle_time / 1000
    frames = [
        RawFrame(i * period + offset, message.frame_id, message.length, _safety(message, i), bus)
        for i in range(20)
        for bus, offset in (("can0", 0.0), ("can1", 0.001))
        if bus == "can0" or i < 10
    ]
    findings = [
        f for f in run_analysis(db, frames, 500_000).findings if f.message_name == message.name
    ]
    assert [(f.category, f.interface) for f in findings] == [("missing_message", "can1")]


def _safety(message, counter: int) -> bytes:
    values = {s.name: max(s.minimum or 0, 0) for s in message.signals}
    data = bytearray(message.encode(values | {"Counter": counter % 16, "Checksum": 0}))
    index = message.get_signal_by_name("Checksum").start // 8
    data[index] = compute_checksum(bytes(data), index)
    return bytes(data)
