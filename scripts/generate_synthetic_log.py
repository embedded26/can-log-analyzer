#!/usr/bin/env python3
"""Generate a synthetic CAN bus log against scripts/sample_vehicle.dbc.

The generated log exercises every fault-detection code path so the whole
pipeline (decode, DLC/range/missing-message/counter/checksum checks, bus-load)
can be demonstrated and tested without real hardware:

  * a normal, fault-free stretch of periodic traffic
  * a frame with a wrong DLC for its message
  * a signal value encoded outside its DBC-defined range
  * an unknown CAN ID not present in the DBC
  * a gap in a periodic message long enough to trip the missing-message timeout
  * a rolling-counter sequence break in the counter/checksum-protected message
  * a corrupted checksum byte in the counter/checksum-protected message

Usage:
    python3 scripts/generate_synthetic_log.py [--out-dir DIR] [--format candump|csv|both]
"""

from __future__ import annotations

import argparse
import random
import sys
from pathlib import Path

import cantools

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))
from can_analyzer.services.log_parser import RawFrame  # noqa: E402

HERE = Path(__file__).resolve().parent
DBC_PATH = HERE / "sample_vehicle.dbc"

ENGINE_ID = "ENGINE_DATA"
SPEED_ID = "VEHICLE_SPEED"
BATTERY_ID = "BATTERY_STATUS"
DOOR_ID = "DOOR_STATUS"
BRAKE_ID = "BRAKE_PEDAL"
TRANS_ID = "TRANSMISSION"
AMBIENT_ID = "AMBIENT_TEMP"
SAFETY_ID = "SAFETY_STATUS"

CHECKSUM_SEED = 0xFF


def _checksum(data: bytes, checksum_byte_idx: int) -> int:
    value = CHECKSUM_SEED
    for i, byte in enumerate(data):
        if i == checksum_byte_idx:
            continue
        value ^= byte
    return value & 0xFF


def generate(seed: int = 42, duration_s: float = 20.0) -> list[RawFrame]:
    random.seed(seed)
    db = cantools.database.load_file(str(DBC_PATH))
    engine = db.get_message_by_name(ENGINE_ID)
    speed = db.get_message_by_name(SPEED_ID)
    battery = db.get_message_by_name(BATTERY_ID)
    door = db.get_message_by_name(DOOR_ID)
    brake = db.get_message_by_name(BRAKE_ID)
    trans = db.get_message_by_name(TRANS_ID)
    ambient = db.get_message_by_name(AMBIENT_ID)
    safety = db.get_message_by_name(SAFETY_ID)

    frames: list[RawFrame] = []
    t = 0.0
    step = 0.01  # 10ms simulation tick
    counter = 0
    # The battery message goes silent starting at this point for long enough
    # (nominal period 0.5s, default timeout factor 3x => 1.5s) to trip the
    # missing-message detector.
    battery_gap_start = duration_s * 0.5
    battery_gap_end = battery_gap_start + 3.0

    next_fire = {
        ENGINE_ID: 0.0,
        SPEED_ID: 0.0,
        BATTERY_ID: 0.0,
        DOOR_ID: 0.0,
        BRAKE_ID: 0.0,
        TRANS_ID: 0.0,
        AMBIENT_ID: 0.0,
        SAFETY_ID: 0.0,
    }
    period = {
        ENGINE_ID: 0.1,
        SPEED_ID: 0.1,
        BATTERY_ID: 0.5,
        DOOR_ID: 0.2,
        BRAKE_ID: 0.05,
        TRANS_ID: 0.1,
        AMBIENT_ID: 1.0,
        SAFETY_ID: 0.1,
    }

    dlc_mismatch_at = duration_s * 0.2
    out_of_range_at = duration_s * 0.3
    unknown_id_at = duration_s * 0.35
    counter_break_at = duration_s * 0.65
    checksum_fail_at = duration_s * 0.75

    dlc_mismatch_done = out_of_range_done = unknown_id_done = False
    counter_break_done = checksum_fail_done = False

    while t < duration_s:
        rpm = 800 + 3000 * abs(random.gauss(0, 0.3))
        rpm = min(rpm, 7900)

        if next_fire[ENGINE_ID] <= t:
            if not dlc_mismatch_done and t >= dlc_mismatch_at:
                # Correctly-encoded payload truncated by one byte: a real bus
                # fault where a node sends a short frame for this ID.
                data = engine.encode(
                    {"EngineRPM": rpm, "CoolantTemp": 90.0, "ThrottlePosition": 40.0},
                    padding=True,
                )
                frames.append(
                    RawFrame(
                        timestamp_s=t, can_id=engine.frame_id, dlc=len(data) - 1, data=data[:-1]
                    )
                )
                dlc_mismatch_done = True
            elif not out_of_range_done and t >= out_of_range_at:
                # Encode (with strict=False) a coolant temperature above the
                # DBC-defined maximum of 150 degC to simulate an overheat spike.
                data = engine.encode(
                    {"EngineRPM": rpm, "CoolantTemp": 175.0, "ThrottlePosition": 40.0},
                    strict=False,
                )
                frames.append(
                    RawFrame(timestamp_s=t, can_id=engine.frame_id, dlc=len(data), data=data)
                )
                out_of_range_done = True
            else:
                data = engine.encode(
                    {"EngineRPM": rpm, "CoolantTemp": 90.0, "ThrottlePosition": 40.0}
                )
                frames.append(
                    RawFrame(timestamp_s=t, can_id=engine.frame_id, dlc=len(data), data=data)
                )
            next_fire[ENGINE_ID] += period[ENGINE_ID]

        if next_fire[SPEED_ID] <= t:
            spd = min(180.0, rpm / 40)
            data = speed.encode({"VehicleSpeed": spd, "WheelSpeedFL": spd})
            frames.append(RawFrame(timestamp_s=t, can_id=speed.frame_id, dlc=len(data), data=data))
            next_fire[SPEED_ID] += period[SPEED_ID]

        if next_fire[BATTERY_ID] <= t:
            if not (battery_gap_start <= t < battery_gap_end):
                data = battery.encode({"BatteryVoltage": 12.6, "BatteryCurrent": -4.2})
                frames.append(
                    RawFrame(timestamp_s=t, can_id=battery.frame_id, dlc=len(data), data=data)
                )
            next_fire[BATTERY_ID] += period[BATTERY_ID]

        if next_fire[DOOR_ID] <= t:
            data = door.encode({"DoorFL": 0, "DoorFR": 0, "DoorRL": 0, "DoorRR": 0})
            frames.append(RawFrame(timestamp_s=t, can_id=door.frame_id, dlc=len(data), data=data))
            next_fire[DOOR_ID] += period[DOOR_ID]

        if next_fire[BRAKE_ID] <= t:
            data = brake.encode({"BrakePosition": 10.0})
            frames.append(RawFrame(timestamp_s=t, can_id=brake.frame_id, dlc=len(data), data=data))
            next_fire[BRAKE_ID] += period[BRAKE_ID]

        if next_fire[TRANS_ID] <= t:
            data = trans.encode({"GearPosition": 4, "OutputShaftSpeed": int(rpm * 0.8)})
            frames.append(RawFrame(timestamp_s=t, can_id=trans.frame_id, dlc=len(data), data=data))
            next_fire[TRANS_ID] += period[TRANS_ID]

        if next_fire[AMBIENT_ID] <= t:
            data = ambient.encode({"AmbientTemp": 22.0})
            frames.append(
                RawFrame(timestamp_s=t, can_id=ambient.frame_id, dlc=len(data), data=data)
            )
            next_fire[AMBIENT_ID] += period[AMBIENT_ID]

        if next_fire[SAFETY_ID] <= t:
            if not counter_break_done and t >= counter_break_at:
                # Skip two counter values to simulate a dropped/duplicated frame
                # on the safety-critical message.
                counter = (counter + 3) % 16
                counter_break_done = True
            payload = bytearray(3)
            payload[0] = 0x01
            payload[1] = counter & 0x0F
            payload[2] = 0
            payload[2] = _checksum(bytes(payload), 2)
            if not checksum_fail_done and t >= checksum_fail_at:
                payload[2] ^= 0xFF  # corrupt the checksum byte
                checksum_fail_done = True
            frames.append(
                RawFrame(
                    timestamp_s=t, can_id=safety.frame_id, dlc=len(payload), data=bytes(payload)
                )
            )
            counter = (counter + 1) % 16
            next_fire[SAFETY_ID] += period[SAFETY_ID]

        if not unknown_id_done and t >= unknown_id_at:
            # A diagnostic/OEM-specific frame with an ID absent from the DBC.
            frames.append(
                RawFrame(
                    timestamp_s=t,
                    can_id=0x7DF,
                    dlc=8,
                    data=bytes([0x02, 0x10, 0x03, 0, 0, 0, 0, 0]),
                )
            )
            unknown_id_done = True

        t = round(t + step, 6)

    return sorted(frames, key=lambda f: f.timestamp_s)


def to_candump(frames: list[RawFrame]) -> str:
    lines = []
    for f in frames:
        lines.append(f"({f.timestamp_s:.6f}) can0 {f.can_id:X}#{f.data.hex().upper()}")
    return "\n".join(lines) + "\n"


def to_csv(frames: list[RawFrame]) -> str:
    lines = ["timestamp,id,dlc,data_hex"]
    for f in frames:
        lines.append(f"{f.timestamp_s:.6f},0x{f.can_id:X},{f.dlc},{f.data.hex().upper()}")
    return "\n".join(lines) + "\n"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", default=str(HERE / "generated"))
    parser.add_argument("--format", choices=["candump", "csv", "both"], default="both")
    parser.add_argument("--duration", type=float, default=20.0)
    parser.add_argument("--seed", type=int, default=42)
    args = parser.parse_args()

    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    frames = generate(seed=args.seed, duration_s=args.duration)

    if args.format in ("candump", "both"):
        path = out_dir / "demo.candump.log"
        path.write_text(to_candump(frames))
        print(f"wrote {len(frames)} frames to {path}")
    if args.format in ("csv", "both"):
        path = out_dir / "demo.csv"
        path.write_text(to_csv(frames))
        print(f"wrote {len(frames)} frames to {path}")


if __name__ == "__main__":
    main()
