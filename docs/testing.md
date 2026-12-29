# Testing Strategy

## Pyramid

```mermaid
flowchart TB
    E2E["End-to-end (manual)<br/>generate synthetic log, run CLI, run API"]
    INT["Integration tests<br/>API with SQLite: upload DBC, ingest log, query findings"]
    UNIT["Unit tests<br/>log parsing, decoding, fault detection, bus load, CLI"]
    E2E --> INT --> UNIT
```

| Level | Files | What is covered |
|---|---|---|
| Unit | `test_log_parser.py`, `test_dbc_service.py`, `test_decode_service.py`, `test_fault_detection.py`, `test_bus_load.py` | candump/CSV parsing and error cases, DBC parsing errors, decode status (decoded/unknown_id/dlc_mismatch), every fault category against the synthetic log, bit-cost model, standard vs. extended frame overhead |
| CLI | `test_cli.py` | Text and JSON report output, exit codes, missing-file error handling |
| Worker | `test_worker.py` | Order of runs, recovery after a killed worker, planned stop, lost database, two workers at once (PostgreSQL) |
| Integration | `test_api.py` | Auth, DBC upload/validation, full run ingestion pipeline, filtered findings/messages queries, 404 handling |

## Running

```bash
./entry.sh test                 # pytest with coverage, JUnit XML in reports/
./entry.sh test -k fault        # subset
./entry.sh lint                 # ruff lint + format check
```

Tests use a temporary SQLite database created fresh for each test, so they need no
external services and run in a few seconds.

## Test fixtures

- `tests/conftest.py` exposes `sample_dbc_text` (the DBC under `scripts/sample_vehicle.dbc`)
  and `sample_frames` (frames from `scripts/generate_synthetic_log.generate()`), so every
  test exercises the same realistic, fault-injected data as the manual demo.
- The synthetic generator deliberately injects one of each fault: a DLC mismatch, an
  out-of-range signal, an unknown CAN ID, a missing-message gap, a counter break and a
  checksum failure, so `test_fault_detection.py::test_synthetic_log_trips_every_fault_category`
  is a single end-to-end assertion that the whole pipeline works together.

## Manual end-to-end verification

1. `./entry.sh generate` writes `scripts/generated/demo.candump.log` and `demo.csv`.
2. `./entry.sh analyze --dbc scripts/sample_vehicle.dbc --log scripts/generated/demo.candump.log`
   prints a text report with all six finding categories and a bus-load percentage.
3. `./entry.sh up && ./entry.sh seed` uploads the same DBC and log through the running API
   and prints links to the summary/findings/bus-load endpoints.

## CI

`.github/workflows/ci.yml` runs lint and tests on every push / pull request, uploads
JUnit and coverage reports, builds the Docker image and validates the compose file.

## Simulated equipment

CI also sends a simulated vehicle log with six kinds of faults to the running service, and expects each to be found.

## PostgreSQL

The suite uses SQLite by default. CI also runs it on PostgreSQL 16, the deployed database,
and checks that the migrations match the models. To do the same locally, point
`TEST_DATABASE_URL` at an empty throwaway database, because the tests drop every table:

```bash
TEST_DATABASE_URL=postgresql+psycopg://user:pass@localhost:5432/scratch ./entry.sh test
```
