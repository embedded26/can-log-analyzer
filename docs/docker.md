# Docker and Environment Setup

## Prerequisites

Docker Engine 24+ with the Compose plugin, Bash, Python 3.11+ (only for local development
and the CLI).

## Quick start

```bash
./entry.sh up         # creates .env with random secrets, builds and starts the stack
./entry.sh generate    # writes a synthetic DBC-backed log under scripts/generated/
./entry.sh seed        # uploads the DBC + log through the running API
```

Open http://localhost:8003/docs and use the `API_KEY` from `.env`.

## Image

The `Dockerfile` is multi-stage:

1. **builder** - installs dependencies into `/opt/venv`.
2. **runtime** - copies only the virtualenv and source, runs as non-root user `app`,
   exposes port 8003 and defines a `HEALTHCHECK` against `/health/live`.

`docker/entrypoint.sh` runs `alembic upgrade head` before starting Uvicorn (role `api`),
or executes any other given command (role `migrate` or arbitrary args).

## Compose services

| Service | Image | Ports | Health check |
|---|---|---|---|
| db | postgres:16-alpine | - | `pg_isready` |
| api | local build | 8003 | `/health/live` |
| worker | local build | - | was active in the last 5 minutes |

## Environment variables

| Variable | Default | Description |
|---|---|---|
| `APP_ENV` | development | Free-form environment name |
| `LOG_LEVEL` | INFO | DEBUG, INFO, WARNING, ERROR |
| `API_PORT` | 8003 | Host port for the API |
| `API_KEY` | - | Required header value for `/api/v1/*` (min 8 chars) |
| `POSTGRES_USER/PASSWORD/DB` | - | Database credentials |
| `DATABASE_URL` | built in compose | SQLAlchemy URL |
| `BUS_BITRATE_BPS` | 500000 | Default nominal bus bitrate for bus-load calculations |
| `BUS_DATA_BITRATE_BPS` | 2000000 | Default bitrate of the CAN FD data phase |
| `BUS_LOAD_WINDOW_S` | 1.0 | Default width of a bus-load sample |
| `MAX_UPLOAD_MB` | 50 | Largest accepted DBC or log file; the worker needs about 15 times the size of a log in memory |
| `WORKER_POLL_INTERVAL_S` | 1.0 | How often the worker looks for a new run |
| `WORKER_HEARTBEAT_FILE` | /tmp/can-analyzer-worker | File that the worker's health check looks at |
| `MISSING_MSG_TIMEOUT_FACTOR` | 3.0 | Default silence multiple of nominal period before a message is flagged missing |

`./entry.sh setup` (or `up`) copies `.env.example` to `.env` and replaces placeholder
secrets with random values. `.env` is git-ignored.

## CLI usage without Docker

The CLI needs no container and no database:

```bash
./entry.sh analyze --dbc scripts/sample_vehicle.dbc --log scripts/generated/demo.candump.log
```

or directly once the virtualenv is set up:

```bash
PYTHONPATH=src python3 -m can_analyzer.cli analyze --dbc <file.dbc> --log <file.log>
```
