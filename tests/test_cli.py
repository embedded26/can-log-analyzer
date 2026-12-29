import json

import pytest

from can_analyzer.cli import main


def test_cli_analyze_text_report(tmp_path, sample_dbc_text, sample_frames, capsys):
    dbc_path = tmp_path / "sample.dbc"
    dbc_path.write_text(sample_dbc_text)
    log_path = tmp_path / "log.candump"
    log_path.write_text(
        "\n".join(
            f"({f.timestamp_s:.6f}) can0 {f.can_id:X}#{f.data.hex().upper()}" for f in sample_frames
        )
    )

    exit_code = main(["analyze", "--dbc", str(dbc_path), "--log", str(log_path)])

    captured = capsys.readouterr()
    assert "CAN Log Analysis Report" in captured.out
    assert "Total findings" in captured.out
    assert exit_code == 1  # critical findings are present in the synthetic log


def test_cli_analyze_json_report(tmp_path, sample_dbc_text, sample_frames, capsys):
    dbc_path = tmp_path / "sample.dbc"
    dbc_path.write_text(sample_dbc_text)
    log_path = tmp_path / "log.csv"
    lines = ["timestamp,id,dlc,data_hex"]
    lines += [
        f"{f.timestamp_s:.6f},0x{f.can_id:X},{f.dlc},{f.data.hex().upper()}" for f in sample_frames
    ]
    log_path.write_text("\n".join(lines))

    main(["analyze", "--dbc", str(dbc_path), "--log", str(log_path), "--format", "csv", "--json"])

    payload = json.loads(capsys.readouterr().out)
    assert payload["total_frames"] == len(sample_frames)
    assert "findings" in payload
    assert payload["finding_count"] == len(payload["findings"])


def test_cli_missing_dbc_file_returns_error(tmp_path, capsys):
    log_path = tmp_path / "log.candump"
    log_path.write_text("(1.0) can0 100#AA\n")

    exit_code = main(["analyze", "--dbc", str(tmp_path / "missing.dbc"), "--log", str(log_path)])

    assert exit_code == 2
    assert "error" in capsys.readouterr().err


def test_cli_reports_skipped_lines(tmp_path, sample_dbc_text, capsys):
    (tmp_path / "sample.dbc").write_text(sample_dbc_text)
    (tmp_path / "log").write_text("(1.0) can0 100#AA\n(2.0) can0 20000080#00\n(3.0) can0 123#R\n")

    main(["analyze", "--dbc", str(tmp_path / "sample.dbc"), "--log", str(tmp_path / "log")])

    assert "Lines skipped     : 2 (error_frame 1, remote 1)" in capsys.readouterr().out


@pytest.mark.parametrize(
    "option",
    ["--window=-1", "--window=1e-9", "--window=inf", "--bitrate=0", "--missing-timeout-factor=nan"],
)
def test_cli_rejects_impossible_options(option):
    with pytest.raises(SystemExit) as exc:
        main(["analyze", "--dbc", "x", "--log", "y", option])
    assert exc.value.code == 2
