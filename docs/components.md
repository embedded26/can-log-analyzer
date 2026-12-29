# Components and Modules

```mermaid
flowchart LR
    main --> routes
    cli --> dbc_service
    cli --> log_parser
    cli --> fault_detection
    cli --> reporting
    routes --> deps
    routes --> schemas
    routes --> dbc_service
    routes --> models
    worker --> dbc_service
    worker --> log_parser
    worker --> fault_detection
    worker --> models
    fault_detection --> decode_service
    fault_detection --> bus_load
    decode_service --> dbc_service
    session --> config
```

| Module | Responsibility | Depends on |
|---|---|---|
| `config` | Typed settings from environment / `.env` | pydantic-settings |
| `logging_config` | JSON log formatter, `log_extra()` helper | stdlib |
| `db.models` | ORM entities: DbcFile, AnalysisRun, Frame, SignalValue, Finding, BusLoadWindow | SQLAlchemy 2 |
| `db.session` | Lazy engine creation, session dependency | config |
| `schemas` | API request/response contracts | pydantic |
| `services.dbc_service` | Parse/describe DBC files, message cycle-time lookup | cantools |
| `services.log_parser` | candump + CSV parsing into `RawFrame` | stdlib |
| `services.decode_service` | Decode one frame against a `cantools` database | dbc_service |
| `services.fault_detection` | Orchestrates decode + every fault check (DLC, range, missing, counter, checksum) | decode_service, bus_load, dbc_service |
| `services.bus_load` | Bit-cost model, windowed %-utilisation | - |
| `services.reporting` | Summary dict, human-readable text report | fault_detection |
| `cli` | Standalone entry point: DBC + log -> text/JSON report, no DB | dbc_service, log_parser, fault_detection, reporting |
| `worker` | Takes pending runs from the database, analyses them, stores the results | dbc_service, log_parser, fault_detection, db.models |
| `api.deps` | API-key check using constant-time comparison | config |
| `api.routes.*` | HTTP handlers (thin; logic lives in `services`) | services, schemas, db.models |
| `main` | FastAPI app factory, middleware, error handler | api.routes |

## Design rules

- Decode, parsing and fault-detection logic (`services/`) are pure, database-free
  functions over dataclasses, so they are usable from both the CLI and the API and are
  fully unit-testable.
- I/O (file reading, DB persistence) stays in `cli.py`, `worker.py` and `api/routes/*`.
- Route handlers stay thin: validation in `schemas`, logic in `services`.
- No module imports from `api` except `main`.
