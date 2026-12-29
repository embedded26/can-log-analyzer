# Database Design

PostgreSQL 16 in production, SQLite for local development and tests. The schema is
managed by Alembic (`migrations/versions/`).

## ER diagram

```mermaid
erDiagram
    DBC_FILES ||--o{ ANALYSIS_RUNS : used_by
    ANALYSIS_RUNS ||--o{ FRAMES : contains
    ANALYSIS_RUNS ||--o{ FINDINGS : raises
    ANALYSIS_RUNS ||--o{ BUS_LOAD_WINDOWS : summarises
    FRAMES ||--o{ SIGNAL_VALUES : decodes_to

    DBC_FILES {
        int id PK
        varchar name
        varchar filename
        text content
        int message_count
        timestamptz uploaded_at
    }
    ANALYSIS_RUNS {
        int id PK
        varchar name
        int dbc_id FK
        varchar log_filename
        int bitrate_bps
        varchar status
        varchar error
        int attempts
        bytea log_data
        varchar log_format
        int data_bitrate_bps
        float window_s
        float missing_timeout_factor
        int total_frames
        float duration_s
        float avg_bus_load_pct
        json skipped_lines
        timestamptz created_at
        timestamptz finished_at
    }
    FRAMES {
        bigint id PK
        int run_id FK
        float timestamp_s
        int can_id
        int dlc
        varchar data_hex
        varchar interface
        boolean is_extended
        boolean is_fd
        varchar message_name
        varchar decode_status
    }
    SIGNAL_VALUES {
        bigint id PK
        bigint frame_id FK
        int run_id FK
        float timestamp_s
        varchar signal_name
        float value
        varchar unit
    }
    FINDINGS {
        int id PK
        int run_id FK
        float timestamp_s
        varchar severity
        varchar category
        int can_id
        varchar message_name
        varchar signal_name
        varchar interface
        text description
        json details
    }
    BUS_LOAD_WINDOWS {
        int id PK
        int run_id FK
        varchar interface
        float window_start_s
        float window_end_s
        int frame_count
        int bit_count
        float load_pct
    }
```

## Tables

| Table | Notes |
|---|---|
| `dbc_files` | DBC source text stored verbatim; re-parsed with `cantools` on every read. |
| `analysis_runs` | One row per decode+fault-detection execution; denormalised summary fields avoid re-aggregating for the common case. `log_data` holds the compressed log until the run has ended. |
| `frames` | Every frame from the log, decoded or not, with its decode status. |
| `signal_values` | One row per decoded signal per frame; `run_id` is denormalised onto this table so filtered queries do not need a join through `frames`. `value` is NULL if the frame held NaN or infinity. |
| `findings` | One row per fault-detection result; `details` carries category-specific structured data (e.g. `{"expected_dlc": 8, "actual_dlc": 7}`). |
| `bus_load_windows` | Fixed-size time windows per interface with frame/bit counts and `%` utilisation. |

## Indexes

| Index | Query it serves |
|---|---|
| `ix_frames_run_ts (run_id, timestamp_s)` | Paging through decoded frames in time order |
| `ix_signal_values_run_name (run_id, signal_name)` | Filtering a run's signal history by name |
| `ix_signal_values_frame (frame_id)` | Signals of a page of frames; cascade when a run is deleted |
| `ix_findings_run_category (run_id, category)` | Filtering findings by category/severity |
| `ix_bus_load_run_start (run_id, window_start_s)` | Bus-load time-series queries |

## Cascades

Deleting a `DbcFile` cascades to its `analysis_runs`; deleting an `AnalysisRun` cascades
to its `frames`, `signal_values` (via `frames` and directly), `findings` and
`bus_load_windows` (`ondelete="CASCADE"` on every foreign key).

## Sizing

A 20-second synthetic demo log produces roughly 1 300 frames and a similar number of
signal rows. A one-hour, 500 kbit/s bus log at a realistic ~30% average load is on the
order of a few million frames; plan retention per run (`DELETE /api/v1/runs/{id}`) rather than
deleting individual tables.

## Migrations

```bash
alembic upgrade head          # apply
alembic downgrade -1          # roll back one revision
alembic revision -m "msg"     # new migration (edit the generated file)
```

Migrations run automatically when the `api` container starts. Revision 0004 rewrites `frames` and
`signal_values` on PostgreSQL, so expect it to take a while on a large database.
