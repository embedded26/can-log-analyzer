from can_analyzer.services.dbc_service import load_dbc
from can_analyzer.services.decode_service import DECODED, DLC_MISMATCH, UNKNOWN_ID, decode_frame
from can_analyzer.services.log_parser import RawFrame


def test_decode_frame_decodes_known_message(sample_dbc_text):
    db = load_dbc(sample_dbc_text)
    message = db.get_message_by_name("ENGINE_DATA")
    data = message.encode({"EngineRPM": 2000.0, "CoolantTemp": 90.0, "ThrottlePosition": 20.0})
    frame = RawFrame(timestamp_s=0.0, can_id=message.frame_id, dlc=len(data), data=data)

    result = decode_frame(db, frame)

    assert result.status == DECODED
    assert result.message_name == "ENGINE_DATA"
    values = {s.name: s.value for s in result.signals}
    assert values["EngineRPM"] == 2000.0
    assert values["CoolantTemp"] == 90.0


def test_decode_frame_unknown_id(sample_dbc_text):
    db = load_dbc(sample_dbc_text)
    frame = RawFrame(timestamp_s=0.0, can_id=0x7DF, dlc=8, data=bytes(8))

    result = decode_frame(db, frame)

    assert result.status == UNKNOWN_ID
    assert result.message_name is None
    assert result.signals == []


def test_decode_frame_dlc_mismatch(sample_dbc_text):
    db = load_dbc(sample_dbc_text)
    message = db.get_message_by_name("ENGINE_DATA")
    full = message.encode({"EngineRPM": 2000.0, "CoolantTemp": 90.0, "ThrottlePosition": 20.0})
    short = full[:-1]
    frame = RawFrame(timestamp_s=0.0, can_id=message.frame_id, dlc=len(short), data=short)

    result = decode_frame(db, frame)

    assert result.status == DLC_MISMATCH
    assert result.expected_dlc == 8


def test_decode_frame_flags_out_of_range_signal(sample_dbc_text):
    db = load_dbc(sample_dbc_text)
    message = db.get_message_by_name("ENGINE_DATA")
    data = message.encode(
        {"EngineRPM": 2000.0, "CoolantTemp": 175.0, "ThrottlePosition": 20.0}, strict=False
    )
    frame = RawFrame(timestamp_s=0.0, can_id=message.frame_id, dlc=len(data), data=data)

    result = decode_frame(db, frame)

    coolant = next(s for s in result.signals if s.name == "CoolantTemp")
    assert coolant.out_of_range is True


def test_extended_frame_does_not_match_a_standard_message(sample_dbc_text):
    db = load_dbc(sample_dbc_text)
    message = db.get_message_by_name("ENGINE_DATA")
    frame = RawFrame(0.0, message.frame_id, message.length, bytes(message.length), extended=True)
    assert decode_frame(db, frame).status == UNKNOWN_ID


def test_can_fd_message_may_be_padded_to_the_next_frame_length():
    db = load_dbc(
        'VERSION ""\nBU_: ECU\nBO_ 256 LONG: 10 ECU\n SG_ Last : 72|8@1+ (1,0) [0|255] "" ECU\n'
    )
    data = bytes([0] * 9 + [7, 0xCC, 0xCC])
    result = decode_frame(db, RawFrame(0.0, 256, 12, data, fd=True))
    assert (result.status, result.signals[0].value) == (DECODED, 7.0)
    longer = decode_frame(db, RawFrame(0.0, 256, 16, bytes(16), fd=True))
    assert (longer.status, longer.expected_dlc) == (DLC_MISMATCH, 12)
