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
- Tagging `vX.Y.Z` publishes `ghcr.io/<owner>/can-log-analyzer:X.Y.Z`.

## Backups

```bash
docker compose exec db pg_dump -U "$POSTGRES_USER" -Fc "$POSTGRES_DB" > backup_$(date +%F).dump
# restore
docker compose exec -T db pg_restore -U "$POSTGRES_USER" -d "$POSTGRES_DB" --clean < backup.dump
```

## Upgrades

```bash
git pull            # or update the image tag
./entry.sh build
./entry.sh up        # api runs migrations on start
./entry.sh health
```

Roll back by redeploying the previous tag and running `alembic downgrade <revision>` if
the release contained a migration.

## Scaling

| Load | Approach |
|---|---|
| Many concurrent uploads | Scale `api` replicas behind the proxy (ingestion is synchronous per request but stateless across requests) |
| Very large logs (millions of frames) | Move ingestion to a background task/queue instead of handling it inline in the request; the `services/` pipeline is already decoupled from the web layer so this is a routing change, not a rewrite |
| Long history of runs | Retention job deleting old `analysis_runs` (cascades to frames/signals/findings/bus-load) |

## CI usage (regression gate)

The CLI's exit code is 0 when no `critical` finding was raised and 1 otherwise, which
makes it usable directly as a CI gate on nightly bus-traffic captures:

```bash
./entry.sh analyze --dbc vehicle.dbc --log overnight.candump.log --json > report.json
```
