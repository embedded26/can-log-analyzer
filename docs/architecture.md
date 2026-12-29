# System Architecture (High-Level Design)

## Context

```mermaid
flowchart LR
    subgraph SRC["Inputs"]
        DBC[DBC file]
        LOG[CAN log<br/>candump or CSV]
    end
    subgraph SYS["CAN Bus Log Analyzer"]
        CLI[CLI]
        API[REST API]
        DB[(PostgreSQL)]
    end
    subgraph OUT["Consumers"]
        ENG[Engineer at a terminal]
        CI[CI / regression gate]
        DASH[Dashboard / report tooling]
    end
    DBC --> CLI
    LOG --> CLI
    DBC --> API
    LOG --> API
    API --> DB
    CLI --> ENG
    CLI --> CI
    API --> DASH
```

The analyzer has two independent front ends over the same decode/fault-detection
engine: a **CLI** for one-shot, no-infrastructure analysis, and a **REST API** backed by
PostgreSQL for storing runs and querying them later.

## Containers

```mermaid
flowchart TB
    subgraph compose["docker compose"]
        api["api<br/>FastAPI + Uvicorn<br/>:8003"]
        db[("db<br/>PostgreSQL 16")]
    end
    worker["worker<br/>analysis"]
    api -- "SQL" --> db
    worker -- "takes pending runs,<br/>stores results" --> db
```

| Container | Responsibility | Scales |
|---|---|---|
| `api` | DBC and log uploads, query endpoints, health | Horizontally (stateless; all state in `db`) |
| `worker` | Decode + fault-detection pipeline for uploaded logs | Horizontally (runs are claimed with row locks) |
| `db` | DBC files, analysis runs, decoded frames/signals, findings, bus-load samples | Vertically |

The CLI (`python -m can_analyzer.cli`) needs none of the containers: it runs the same
`services/` package in-process against local files.

## Data flow for one analysis run

```mermaid
sequenceDiagram
    autonumber
    participant U as Caller (CLI or worker)
    participant DBCS as dbc_service
    participant LOGP as log_parser
    participant DEC as decode_service
    participant FD as fault_detection
    participant BL as bus_load
    participant DB as PostgreSQL (worker only)

    U->>DBCS: load_dbc(dbc_text)
    DBCS-->>U: cantools Database
    U->>LOGP: parse_log(log_text, format)
    LOGP-->>U: RawFrame[] sorted by timestamp
    U->>FD: run_analysis(db, frames, bitrate, ...)
    loop each frame
        FD->>DEC: decode_frame(db, frame)
        DEC-->>FD: status, message, signals
        FD->>FD: check DLC, range, counter, checksum
    end
    FD->>FD: check missing/timed-out messages
    FD->>BL: compute_bus_load(frames, bitrate, window)
    BL-->>FD: bus-load samples
    FD-->>U: AnalysisResult (frames, findings, bus-load)
    opt worker
        U->>DB: persist frames, signals, findings, bus-load windows
    end
```

## Key design choices

- **Shared engine, two front ends.** All decode and fault-detection logic lives in
  `services/`, used identically by the CLI and the API, so findings are always
  consistent between the two. See [ADR-0001](adr/0001-shared-engine-two-frontends.md).
- **Store the DBC verbatim, re-parse on read.** `DbcFile.content` keeps the exact
  uploaded text; `cantools` re-parses it on demand instead of normalising it into
  relational tables, which would be lossy for arbitrary DBC features.
- **No bit-stuffing simulation for bus load.** A conservative, repeatable nominal
  bit-cost model is used instead of a bit-accurate (data-dependent) simulation. See
  [ADR-0002](adr/0002-nominal-bus-load-model.md).
- **Generic counter/checksum scheme.** Any message with `Counter` + `Checksum` signals
  is checked with a scheme designed for this project, not a real vehicle manufacturer's
  proprietary algorithm. See [ADR-0003](adr/0003-generic-counter-checksum-scheme.md).

- **Background worker for uploads.** The database is the queue, so there is no broker to run. See
  [ADR-0004](adr/0004-database-backed-worker.md).

## Failure handling

| Failure | Behaviour |
|---|---|
| Malformed DBC | `DbcParseError` -> CLI exits 2 / API returns 400 |
| Malformed log line | Skipped and counted |
| Log without a usable frame | `LogParseError` -> CLI exits 2 / the run ends as `failed` with the reason |
| Worker stops or dies in the middle of a run | Nothing was committed; the run is taken again, at most 3 times |
| Unknown DBC id on run creation | API returns 404 |
| Database down | `/health/ready` returns 503; the worker waits and tries again; results are written in one transaction per run |

## Extensions

Live SocketCAN capture, CAN XL, J1939 PGN/SPN decoding on top of
raw signals, UDS diagnostic session reassembly, and a persistent catalogue of
message/signal definitions independent of the originating DBC file.
