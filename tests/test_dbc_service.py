import pytest

from can_analyzer.services.dbc_service import DbcParseError, describe_messages, load_dbc


def test_load_dbc_parses_sample(sample_dbc_text):
    db = load_dbc(sample_dbc_text)
    names = {m.name for m in db.messages}
    assert "ENGINE_DATA" in names
    assert "SAFETY_STATUS" in names


def test_load_dbc_rejects_garbage():
    with pytest.raises(DbcParseError):
        load_dbc("this is not a dbc file at all {{{")


def test_describe_messages_includes_cycle_time_and_signal_ranges(sample_dbc_text):
    db = load_dbc(sample_dbc_text)
    described = describe_messages(db)
    engine = next(m for m in described if m["name"] == "ENGINE_DATA")
    assert engine["cycle_time_ms"] == 100
    rpm = next(s for s in engine["signals"] if s["name"] == "EngineRPM")
    assert rpm["minimum"] == 0
    assert rpm["maximum"] == 8000
