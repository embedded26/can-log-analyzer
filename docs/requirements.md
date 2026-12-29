# Requirements and Problem Statement

## Problem

Engineers debugging CAN bus traffic on a vehicle, machine or test bench usually start
from a raw trace: a `candump` capture or a logger CSV export full of hex arbitration IDs
and hex payload bytes. Making sense of it requires:

- A DBC (CAN database) file to translate IDs and byte ranges into named signals with
  the correct scaling, offset and physical units.
- Manual, error-prone cross-checking against the DBC for anything that looks wrong:
  wrong frame length, a signal pinned at a suspicious value, a message that stopped
  arriving, or a safety-critical message whose rolling counter or checksum does not add
  up.
- A rough sense of how busy the bus is, since a bus running close to saturation drops
  frames and inflates latency long before anyone notices functional symptoms.

Doing this by hand in a spreadsheet does not scale past a few hundred frames, and
general-purpose log viewers rarely understand DBC semantics or encode fault-detection
rules that are specific to CAN (DLC mismatches, rolling counters, checksums).

## Goal

Provide a small, self-hosted **CAN bus log analyzer** that decodes a log against a DBC
file and reports a structured set of findings, available both as a one-shot CLI report
and as a REST API/database for building dashboards or regression gates around it.

## Stakeholders

| Stakeholder | Need |
|---|---|
| Firmware / embedded engineers | Decode logs quickly without writing one-off scripts |
| Integration / test engineers | Automated pass/fail gate for overnight bus-traffic captures |
| Functional safety engineers | Confirmation that counter/checksum-protected messages behave |
| Tooling / CI | A CLI exit code and a queryable API for dashboards and regression suites |

## Functional requirements

| ID | Requirement |
|---|---|
| FR-1 | Parse a DBC file (messages, signals, scaling/offset, min/max, cycle time) with `cantools`. |
| FR-2 | Parse CAN logs in candump/SocketCAN text format and in a simple CSV format, auto-detecting the format. |
| FR-2a | Accept classic CAN and CAN FD frames (up to 64 data bytes), from one or more interfaces. |
| FR-3 | Decode raw frames into physical signal values using the DBC definitions. |
| FR-4 | Detect DLC mismatches: a frame whose length does not match the DBC-defined length for its message. |
| FR-5 | Detect unknown CAN IDs: frames present in the log but not defined in the DBC. |
| FR-6 | Detect signal out-of-range violations against the DBC-defined minimum/maximum. |
| FR-7 | Detect missing/timed-out periodic messages: no frame for `factor x nominal_period` based on the DBC `GenMsgCycleTime` attribute. |
| FR-8 | Compute bus-load percentage utilisation over configurable time windows, given a bitrate. |
| FR-9 | Detect rolling-counter sequence breaks and checksum failures for messages that define a `Counter` and `Checksum` signal. |
| FR-10 | Provide a CLI (`can-analyzer analyze`) that runs the full pipeline against a DBC+log pair with no database, printing a human-readable or JSON report. |
| FR-11 | Provide a REST API to upload a DBC, ingest a log, and query decoded messages, findings and bus-load series for a run. Analysis runs in the background. |
| FR-12 | Provide a synthetic log generator and sample DBC so the whole pipeline is testable without real hardware. |

## Non-functional requirements

| ID | Requirement |
|---|---|
| NFR-1 | All findings are reproducible: the same DBC + log always produces the same findings. |
| NFR-2 | The CLI must work standalone (no database, no network) for offline/air-gapped use. |
| NFR-3 | All configuration through environment variables; no secrets in the image or repository. |
| NFR-4 | Every API call except health checks requires an API key. |
| NFR-5 | JSON structured logs to stdout for log aggregation. |
| NFR-6 | Liveness and readiness endpoints for orchestration. |
| NFR-7 | Schema changes are versioned through migrations. |
| NFR-8 | Analysing a log of a few hundred thousand frames takes well under a minute on a laptop-class machine. |
| NFR-9 | A run shows either all of its results or none, and survives a restart of the worker. |

## Out of scope

Live capture from a physical CAN interface (SocketCAN device access), CAN XL,
J1939/UDS transport-layer reassembly, and any real OEM-proprietary
counter/checksum algorithm (the rolling-counter/checksum scheme implemented here is
generic and designed for this project). These are listed as extensions in
[architecture.md](architecture.md#extensions).
