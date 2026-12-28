import pytest

from can_analyzer.services.log_parser import (
    LogParseError,
    detect_format,
    parse_candump_line,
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
    frames = parse_log(text, fmt="csv").frames
    assert len(frames) == 2
    assert frames[0].can_id == 0x100
    assert frames[0].data_hex == "0011223344556677"
    assert frames[1].can_id == 0x101


def test_parse_csv_without_header():
    frames = parse_log("1.0,100,8,0011223344556677\n", fmt="csv").frames
    assert len(frames) == 1
    assert frames[0].can_id == 0x100


@pytest.mark.parametrize(
    ("line", "reason"),
    [
        ("(1.0) can0 123##1112233", "can_fd"),
        ("(1.0) can0 123#R", "remote"),
        ("(1.0) can0 123#R8", "remote"),
        ("(1.0) can0 20000080#0000000000000000", "error_frame"),
        ("(1.0) can0 123#ABC", "malformed"),
        ("(1.0) can0 123#112233445566778899", "can_fd"),
        ("(1.0) can0 FFFFFFFF#11", "error_frame"),
        ("(1.0) can0 4000", "malformed"),
        ("-- marker --", "malformed"),
    ],
)
def test_other_candump_lines_are_skipped_and_counted(line, reason):
    parsed = parse_log(f"{line}\n(2.0) can0 100#AA\n")
    assert [f.can_id for f in parsed.frames] == [0x100]
    assert parsed.skipped == {reason: 1}


@pytest.mark.parametrize(
    ("line", "reason"),
    [
        ("0.1,0x123,2,ZZZZ", "malformed"),
        ("0.1,0x123,xx,0011", "malformed"),
        ("0.1,0x123", "malformed"),
        ("nan,0x123,1,00", "malformed"),
        ("0.1,-5,1,00", "malformed"),
        ("0.1,0x123,-1,00", "malformed"),
        ('0.1,"0x12', "malformed"),
        ("0.1,0x123,12,001122334455667788990011", "can_fd"),
    ],
)
def test_bad_csv_rows_are_skipped_and_counted(line, reason):
    parsed = parse_log(f"timestamp,id,dlc,data_hex\n{line}\n2.0,0x100,1,AA\n")
    assert [f.can_id for f in parsed.frames] == [0x100]
    assert parsed.skipped == {reason: 1}


def test_log_without_any_usable_frame_names_the_first_problem():
    with pytest.raises(LogParseError, match="CAN FD frame"):
        parse_log("(1.0) can0 123##1112233\n(2.0) can0 123#R\n")


def test_eight_digit_id_is_extended_even_if_its_value_is_low():
    standard, extended = parse_log("(1.0) can0 123#AA\n(2.0) can0 00000123#AA\n").frames
    assert standard.can_id == extended.can_id
    assert (standard.is_extended_id, extended.is_extended_id) == (False, True)


def test_direction_suffix_is_accepted():
    assert parse_log("(1.0) can0 123#AABB R\n").frames[0].data == b"\xaa\xbb"


def test_detect_format_candump():
    assert detect_format("(1.0) can0 100#AA\n") == "candump"


def test_detect_format_csv():
    assert detect_format("timestamp,id,dlc,data_hex\n1.0,0x100,1,AA\n") == "csv"


def test_detect_format_empty_raises():
    with pytest.raises(LogParseError):
        detect_format("")


def test_parse_log_sorts_by_timestamp():
    text = "(2.0) can0 100#AA\n(1.0) can0 101#BB\n"
    frames = parse_log(text, fmt="auto").frames
    assert [f.timestamp_s for f in frames] == [1.0, 2.0]
