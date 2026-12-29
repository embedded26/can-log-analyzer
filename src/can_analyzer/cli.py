"""Command-line entry point: run the decode + fault-detection pipeline directly
against a DBC file and a log file, with no database or API required.

Usage:
    python -m can_analyzer.cli analyze --dbc path/to.dbc --log path/to.log \\
        [--format auto|candump|csv] [--bitrate 500000] [--window 1.0] \\
        [--data-bitrate 2000000] [--missing-timeout-factor 3.0] [--json]
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections.abc import Callable

from can_analyzer.services.bus_load import MIN_WINDOW_S, TooManyWindowsError
from can_analyzer.services.dbc_service import DbcParseError, load_dbc
from can_analyzer.services.fault_detection import run_analysis
from can_analyzer.services.log_parser import LogParseError, parse_log
from can_analyzer.services.reporting import build_summary, render_text_report


def _number_above(minimum: float, convert: Callable[[str], float]) -> Callable[[str], float]:
    def parse(text: str) -> float:
        value = convert(text)
        if not math.isfinite(value) or value <= minimum:
            raise argparse.ArgumentTypeError(f"must be a number above {minimum:g}")
        return value

    return parse


def _window(text: str) -> float:
    value = float(text)
    if not MIN_WINDOW_S <= value < math.inf:
        raise argparse.ArgumentTypeError(f"must be a number of at least {MIN_WINDOW_S:g}")
    return value


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="can-analyzer", description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)

    analyze = sub.add_parser("analyze", help="decode a log against a DBC and report faults")
    analyze.add_argument("--dbc", required=True, help="path to the .dbc file")
    analyze.add_argument("--log", required=True, help="path to the CAN log file")
    analyze.add_argument(
        "--format", default="auto", choices=["auto", "candump", "csv"], help="log file format"
    )
    analyze.add_argument(
        "--bitrate",
        type=_number_above(0, int),
        default=500_000,
        help="nominal bus bitrate (bps)",
    )
    analyze.add_argument(
        "--data-bitrate",
        type=_number_above(0, int),
        default=2_000_000,
        dest="data_bitrate",
        help="bitrate of the CAN FD data phase, for frames that switch to it (bps)",
    )
    analyze.add_argument("--window", type=_window, default=1.0, help="bus-load window size (s)")
    analyze.add_argument(
        "--missing-timeout-factor",
        type=_number_above(1, float),
        default=3.0,
        dest="missing_timeout_factor",
        help="flag a periodic message as missing after factor x its nominal period of silence",
    )
    analyze.add_argument("--json", action="store_true", help="print machine-readable JSON")
    return parser


def _cmd_analyze(args: argparse.Namespace) -> int:
    try:
        with open(args.dbc, encoding="utf-8") as fh:
            db = load_dbc(fh.read())
    except (OSError, UnicodeDecodeError, DbcParseError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    try:
        with open(args.log, encoding="utf-8") as fh:
            parsed = parse_log(fh.read(), fmt=args.format)
    except (OSError, UnicodeDecodeError, LogParseError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    try:
        result = run_analysis(
            db,
            parsed.frames,
            bitrate_bps=args.bitrate,
            data_bitrate_bps=args.data_bitrate,
            missing_timeout_factor=args.missing_timeout_factor,
            window_s=args.window,
        )
    except TooManyWindowsError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    result.skipped_lines = dict(parsed.skipped)

    if args.json:
        payload = build_summary(result)
        payload["findings"] = [
            {
                "timestamp_s": f.timestamp_s,
                "severity": f.severity,
                "category": f.category,
                "can_id": f.can_id,
                "interface": f.interface,
                "message_name": f.message_name,
                "signal_name": f.signal_name,
                "description": f.description,
                "details": f.details,
            }
            for f in result.findings
        ]
        print(json.dumps(payload, indent=2))
    else:
        print(render_text_report(result))

    has_critical = any(f.severity == "critical" for f in result.findings)
    return 1 if has_critical else 0


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.command == "analyze":
        return _cmd_analyze(args)
    parser.print_help()
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
