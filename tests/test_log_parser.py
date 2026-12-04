import pytest

from can_analyzer.services.log_parser import (
    LogParseError,
    detect_format,
    parse_candump_line,
    parse_csv,
    parse_log,
)


def test_parse_candump_line():
    frame = parse_candump_line("(1699999999.123456) can0 100#DEADBEEF01234567")
    assert frame is not None
    assert frame.can_id == 0x100
    assert frame.data == bytes.fromhex("DEADBEEF01234567")
    assert frame.dlc == 8
    assert frame.interface == "can0"
    assert frame.timestamp_s == pytest.approx(1699999999.123456)


def test_parse_candump_line_empty_data():
    frame = parse_candump_line("(1.0) can0 7DF#")
    assert frame is not None
    assert frame.dlc == 0
    assert frame.data == b""


def test_parse_candump_line_rejects_garbage():
    with pytest.raises(LogParseError):
        parse_candump_line("not a candump line at all")


def test_parse_candump_blank_line_is_skipped():
    assert parse_candump_line("   ") is None


def test_parse_csv_with_header():
    text = "timestamp,id,dlc,data_hex\n1.0,0x100,8,0011223344556677\n2.0,0x101,2,AABB\n"
    frames = list(parse_csv(text))
    assert len(frames) == 2
    assert frames[0].can_id == 0x100
    assert frames[0].data_hex == "0011223344556677"
    assert frames[1].can_id == 0x101


def test_parse_csv_without_header():
    text = "1.0,100,8,0011223344556677\n"
    frames = list(parse_csv(text))
    assert len(frames) == 1
    assert frames[0].can_id == 0x100


def test_parse_csv_rejects_short_rows():
    with pytest.raises(LogParseError):
        list(parse_csv("1.0,0x100\n"))


def test_detect_format_candump():
    assert detect_format("(1.0) can0 100#AA\n") == "candump"


def test_detect_format_csv():
    assert detect_format("timestamp,id,dlc,data_hex\n1.0,0x100,1,AA\n") == "csv"


def test_detect_format_empty_raises():
    with pytest.raises(LogParseError):
        detect_format("")


def test_parse_log_sorts_by_timestamp():
    text = "(2.0) can0 100#AA\n(1.0) can0 101#BB\n"
    frames = parse_log(text, fmt="auto")
    assert [f.timestamp_s for f in frames] == [1.0, 2.0]
