# CAN Bus Log Analyzer

[![CI](https://github.com/embedded26/can-log-analyzer/actions/workflows/ci.yml/badge.svg)](https://github.com/embedded26/can-log-analyzer/actions/workflows/ci.yml)
[![OpenSSF Scorecard](https://api.scorecard.dev/projects/github.com/embedded26/can-log-analyzer/badge)](https://scorecard.dev/viewer/?uri=github.com/embedded26/can-log-analyzer)
![Python](https://img.shields.io/badge/python-3.11%2B-blue)
![License](https://img.shields.io/badge/license-MIT-green)

A **DBC-based CAN bus log decoder and fault analyzer** for automotive/industrial
embedded engineers debugging bus traffic: decode raw `candump`/CSV logs into physical
signal values and get a structured report of DLC mismatches, unknown IDs, out-of-range
signals, missing periodic messages, rolling-counter breaks and checksum failures - as a
CLI, or as a FastAPI + PostgreSQL service.

## The problem

Debugging CAN bus traffic usually starts from a raw hex trace. Translating it into
meaningful signals and spotting what is actually wrong (a dropped frame, a sensor stuck
out of range, a safety message gone silent) is slow and error-prone when done by hand,
and general-purpose log viewers do not understand DBC semantics or CAN-specific fault
patterns.

## What this project does

- Parses **DBC** files with `cantools` and decodes raw frames into scaled, named signal
  values with their physical units.
- Parses **candump/SocketCAN** text logs and a simple **CSV** format, auto-detecting
  which one it is reading. **CAN FD** frames with up to 64 bytes are supported.
- Detects **DLC mismatches**, **unknown CAN IDs**, **out-of-range signals**, **missing/
  timed-out periodic messages** (from the DBC's `GenMsgCycleTime`), **rolling-counter
  sequence breaks** and **checksum failures** (generic scheme, see
  [ADR-0003](docs/adr/0003-generic-counter-checksum-scheme.md)).
- Computes **bus-load %-utilisation** over configurable time windows for a given
  bitrate, separately for each interface in the log.
- Analyses large logs in a **background worker**, so an upload returns at once.
- Ships a **synthetic DBC + log generator** so the whole pipeline is testable without
  real hardware, deliberately injecting one of every fault.
- Works as a **CLI** (no database needed) or as a **REST API** backed by PostgreSQL
  (OpenAPI at `/docs`).

```mermaid
flowchart LR
    DBC[DBC file] --> ENGINE[Decode + fault-detection engine]
    LOG[candump / CSV log] --> ENGINE
    DBC --> API[REST API]
    LOG --> API
    ENGINE --> CLI[CLI report]
    API --> DB[(PostgreSQL)]
    DB --> WORKER[Background worker]
    WORKER --> ENGINE
```

## Quick start

Requirements: Docker with Compose, Bash.

```bash
git clone https://github.com/embedded26/can-log-analyzer.git
cd can-log-analyzer
./entry.sh generate   # writes scripts/generated/demo.candump.log + demo.csv
./entry.sh analyze --dbc scripts/sample_vehicle.dbc \
                     --log scripts/generated/demo.candump.log
```

That prints a text report with every fault category and a bus-load percentage, no
Docker or database required. To use the API instead:

```bash
./entry.sh up      # generates .env with random secrets, builds and starts the stack
./entry.sh seed    # uploads the demo DBC + log through the running API
```

- API docs: http://localhost:8003/docs (use `API_KEY` from `.env` with **Authorize**)
- Logs: `./entry.sh logs api`

## entry.sh commands

| Command | Description |
|---|---|
| `setup` | Create `.env` and a local virtualenv |
| `up` / `down` / `restart` / `ps` / `logs` | Manage the Docker stack |
| `generate` | Write a synthetic DBC-backed log for demos |
| `analyze` | Run the CLI directly against a log+DBC pair (no DB/API needed) |
| `seed` | Upload the demo DBC + log through the running API |
| `health` | Call the health endpoints |
| `dev` | Run the API and the worker locally with SQLite |
| `test` / `lint` / `format` | Quality checks |
| `backup` / `restore` | Write the database to a file, or replace it with one |
| `lock` | Update the pinned package versions |
| `clean` | Remove containers, stored data and caches |

## Project structure

```
├── src/can_analyzer/        Application code (API, CLI, services, DB models)
├── migrations/              Alembic database migrations
├── tests/                   Unit, CLI and API tests
├── docs/                    Architecture, design, API, operations docs
├── scripts/                 Sample DBC, synthetic log generator, demo seeding
├── docker-compose.yml       db, api, worker
├── Dockerfile               Multi-stage, non-root image with health check
└── entry.sh                 Single entry point for all workflows
```

## Documentation

Start at [docs/README.md](docs/README.md): requirements, architecture, low-level design,
database (ER diagram), API, deployment, testing, security and runbook, plus ADRs.

## Tech stack

Python 3.15, FastAPI, SQLAlchemy 2, Alembic, PostgreSQL 16, cantools, Docker, GitHub
Actions, pytest, ruff.

## License

MIT, see [LICENSE](LICENSE).
