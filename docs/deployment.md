# Deployment and Infrastructure

## Deployment view

```mermaid
flowchart LR
    subgraph BENCH["Test bench / CI runner"]
        LOGGER[CAN logger / SocketCAN capture]
    end
    subgraph HOST["Server or workstation"]
        direction TB
        api
        worker
        db[(PostgreSQL volume)]
    end
    subgraph USERS["Consumers"]
        eng[Engineers]
        ci[CI pipeline]
    end
    LOGGER -- "log file (candump/CSV)" --> api
    api -- "8003/tcp via reverse proxy" --> eng
    ci -- "CLI, no network needed" --> LOGGER
```

The analyzer is an offline/batch tool: logs are captured by whatever logger or
SocketCAN tooling the bench uses, then handed to the analyzer (CLI or API) after the
fact. No component here talks to a live CAN bus.

## Production checklist

1. Copy the repository (or pull the image from GHCR) to the target host.
2. `./entry.sh setup`, then edit `.env`: strong `API_KEY`, database password,
   `APP_ENV=production`.
3. Put the API behind a reverse proxy with TLS (nginx, Traefik or Caddy) if it needs to
   be reached outside the host.
4. `./entry.sh up`, then `./entry.sh health`.
5. Upload DBC files and ingest logs through the API, or use the CLI directly in CI.
6. Schedule database backups and a retention policy for old runs.

## Images and releases

- CI builds the image on every push and validates the compose file.
- The `Release` workflow, started with a version, publishes `ghcr.io/<owner>/can-log-analyzer:vX.Y.Z`.

## Backups

```bash
./entry.sh backup                # writes the database to backups/<time>.dump
./entry.sh restore <file>        # stops the services, loads the file, starts them again
```

Run `backup` from cron and copy the files to another machine, together with `.env`: it holds the
passwords, and the backup does not. `restore` keeps the data it replaces in a second database and says
how to delete it. If the backup cannot be loaded, the current database stays as it is, and `./entry.sh up` starts the services
again. CI runs both commands on every change.

## Upgrades

```bash
git pull            # or update the image tag
./entry.sh build
./entry.sh up        # api runs migrations, then the worker starts
./entry.sh health
```

Roll back by redeploying the previous tag and running `alembic downgrade <revision>` if
the release contained a migration.

## Scaling

| Load | Approach |
|---|---|
| Many uploads | Start more workers: `docker compose up -d --scale worker=3` |
| Very large logs (millions of frames) | Raise `MAX_UPLOAD_MB` and give the worker about 15 times that much memory. It stores roughly 10 000 frames per second |
| Long history of runs | Retention job that calls `DELETE /api/v1/runs/{id}` for old runs |

## CI usage (regression gate)

The CLI's exit code is 0 when no `critical` finding was raised and 1 otherwise, which
makes it usable directly as a CI gate on nightly bus-traffic captures:

```bash
./entry.sh analyze --dbc vehicle.dbc --log overnight.candump.log --json > report.json
```
