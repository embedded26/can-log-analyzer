"""Build machine-readable summaries and a human-readable text report for an analysis run."""

from __future__ import annotations

from collections import Counter

from can_analyzer.services.bus_load import average_load_by_interface
from can_analyzer.services.fault_detection import AnalysisResult


def build_summary(result: AnalysisResult) -> dict:
    by_severity = Counter(f.severity for f in result.findings)
    by_category = Counter(f.category for f in result.findings)
    return {
        "total_frames": result.total_frames,
        "skipped_lines": dict(result.skipped_lines),
        "duration_s": round(result.duration_s, 3),
        "avg_bus_load_pct": result.avg_bus_load_pct,
        "peak_bus_load_pct": max((s.load_pct for s in result.bus_load), default=0.0),
        "finding_count": len(result.findings),
        "findings_by_severity": dict(by_severity),
        "findings_by_category": dict(by_category),
    }


def render_text_report(result: AnalysisResult, title: str = "CAN Log Analysis Report") -> str:
    summary = build_summary(result)
    lines = [title, "=" * len(title), ""]
    lines.append(f"Frames analysed   : {summary['total_frames']}")
    if summary["skipped_lines"]:
        reasons = ", ".join(f"{k} {v}" for k, v in sorted(summary["skipped_lines"].items()))
        lines.append(f"Lines skipped     : {sum(summary['skipped_lines'].values())} ({reasons})")
    lines.append(f"Log duration      : {summary['duration_s']:.2f} s")
    lines.append(f"Average bus load  : {summary['avg_bus_load_pct']:.2f} %")
    lines.append(f"Peak bus load     : {summary['peak_bus_load_pct']:.2f} %")
    by_interface = average_load_by_interface(result.bus_load)
    if len(by_interface) > 1:
        loads = ", ".join(f"{name} {load:.2f} %" for name, load in by_interface.items())
        lines.append(f"Average per bus   : {loads}")
    lines.append(f"Total findings    : {summary['finding_count']}")
    lines.append("")

    if summary["findings_by_severity"]:
        lines.append("By severity:")
        for sev in ("critical", "warning", "info"):
            count = summary["findings_by_severity"].get(sev, 0)
            if count:
                lines.append(f"  {sev:<9} {count}")
        lines.append("")

    if summary["findings_by_category"]:
        lines.append("By category:")
        for cat, count in sorted(summary["findings_by_category"].items()):
            lines.append(f"  {cat:<18} {count}")
        lines.append("")

    if result.findings:
        lines.append("Findings:")
        lines.append("-" * 60)
        for f in result.findings:
            prefix = f"[{f.timestamp_s:>10.3f}s] {f.severity.upper():<8} {f.category:<16}"
            lines.append(f"{prefix} {f.description}")
    else:
        lines.append("No findings - log is clean.")

    return "\n".join(lines) + "\n"
