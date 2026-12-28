# Low-Level Design

## Package layout

```
src/can_analyzer/
├── config.py            Settings (pydantic-settings, env driven)
├── logging_config.py    JSON log formatter
├── main.py               FastAPI app factory, middleware, error handler
├── cli.py                `python -m can_analyzer.cli analyze ...`
├── schemas.py            Request/response models
├── api/
│   ├── deps.py           API-key authentication
│   └── routes/           health.py, dbc.py, runs.py, messages.py, findings.py, busload.py
├── db/
│   ├── base.py           Declarative base
│   ├── models.py         DbcFile, AnalysisRun, Frame, SignalValue, Finding, BusLoadWindow
│   └── session.py        Engine / session factory
└── services/
    ├── dbc_service.py     Load/describe DBC files (cantools)
    ├── log_parser.py      candump + CSV parsing
    ├── decode_service.py  Decode one frame against the DBC
    ├── fault_detection.py Orchestrates decode + all fault checks
    ├── bus_load.py         Bit-cost model and windowed utilisation
    └── reporting.py        Summary dict + human-readable text report
```

## Class / data-flow diagram

```mermaid
classDiagram
    class RawFrame {
        +timestamp_s: float
        +can_id: int
        +dlc: int
        +data: bytes
        +interface: str
    }
    class DecodeResult {
        +status: str
        +message_name: str
        +expected_dlc: int
        +signals: DecodedSignal[]
    }
    class DecodedSignal {
        +name: str
        +value: float
        +out_of_range: bool
    }
    class AnalysisResult {
        +frames: FrameRecord[]
        +findings: FindingRecord[]
        +bus_load: BusLoadSample[]
    }
    class FindingRecord {
        +severity: str
        +category: str
        +description: str
    }
    RawFrame --> DecodeResult : decode_frame(db, frame)
    DecodeResult --> DecodedSignal
    DecodeResult --> AnalysisResult : run_analysis()
    AnalysisResult --> FindingRecord
```

`decode_frame` and `compute_bus_load` are pure functions over plain dataclasses, so
`run_analysis` (the orchestrator) and every fault check are fully unit-testable without
a database.

## Log parsing (`log_parser.parse_log`)

Each line gives a frame or raises `SkippedLine` with a reason. `parse_log` counts the reasons
and raises `LogParseError` only when no frame is left. A log is taken as candump if any line
has that shape, so a damaged first line does not decide the format.

## Decode algorithm (`decode_service.decode_frame`)

1. Look up the message by CAN ID and ID length (11 or 29 bits) in the `cantools` database. Unknown -> status
   `unknown_id`, no signals.
2. Compare the frame's DLC with the message's defined length. Mismatch -> status
   `dlc_mismatch`, but decoding still proceeds on a best-effort basis.
3. Decode with `allow_truncated=True, allow_excess=True` so a short or padded frame still
   yields whatever signals fit, instead of raising.
4. Wrap each decoded value with its DBC minimum/maximum so range checks are a simple
   property (`DecodedSignal.out_of_range`).

## Fault-detection algorithm (`fault_detection.run_analysis`)

Frames are processed once, in timestamp order:

1. Decode the frame (above). Record a `FrameRecord` regardless of outcome.
2. `unknown_id` / `dlc_mismatch` -> emit a finding immediately.
3. Every decoded signal whose value is outside `[minimum, maximum]` -> `out_of_range`
   finding (one per offending signal).
4. If the message defines `Counter` + `Checksum` signals (case-insensitive), validate:
   - the counter increments by exactly 1 modulo 16 since the last frame of that message;
   - the checksum byte matches `compute_checksum()` (see
     [ADR-0003](adr/0003-generic-counter-checksum-scheme.md)).
5. If the message has a nominal period (DBC `GenMsgCycleTime`), compare the gap since
   the last frame of that message against `missing_timeout_factor x nominal_period`; a
   gap that exceeds it raises a `missing_message` finding **at the recovery frame**, so a
   message that goes silent and later resumes is still caught mid-log, not only at the
   end of the file.
6. After the loop, any periodic message never seen at all, or still silent when the log
   ends, is also reported as `missing_message`.
7. `bus_load.compute_bus_load()` buckets all frames into fixed windows (default 1 s) and
   turns bit counts into a percentage of the configured bitrate's capacity.

## Bit-cost model

See [bus_load.py](../src/can_analyzer/services/bus_load.py) and
[ADR-0002](adr/0002-nominal-bus-load-model.md) for the exact overhead constants used
(47 bits standard / 67 bits extended, plus 8 bits per data byte, no bit-stuffing).

## Counter/checksum scheme

See [ADR-0003](adr/0003-generic-counter-checksum-scheme.md). In short:
`checksum_byte = 0xFF XOR (XOR of every other payload byte)`, and the 4-bit counter must
increment by one, wrapping at 16.

## Request handling

Each HTTP request passes through a middleware that assigns/propagates `X-Request-ID`,
measures latency and writes one JSON log line. Unhandled exceptions return a generic
500 body (no stack traces to clients) and are logged with the traceback. The `POST
/api/v1/runs` handler runs the whole pipeline synchronously and commits all rows
(frames, signals, findings, bus-load windows) in a single transaction per run. It is a
plain function, so FastAPI runs it in a worker thread and other requests are still served.
Frames are written in batches of 1000.
