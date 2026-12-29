# Operations Runbook

## Health

```bash
./entry.sh ps        # container status
./entry.sh health     # /health/live and /health/ready
./entry.sh logs api
./entry.sh logs worker
```

| Signal | Healthy value |
|---|---|
| `/health/ready` | 200 `{"database":"up"}` |
| `POST /api/v1/runs` | 202 with `status: "pending"`, `completed` soon after |
| `worker` container | healthy |

Logs are JSON, one object per line, so they can be filtered with `jq`:

```bash
docker compose logs api --no-log-prefix | jq 'select(.status >= 400)'
```

## Metrics

`/metrics` counts requests by route and status, and measures how long they take. A crash counts as
status 500. It needs the API key, so tell Prometheus to send it:

```yaml
scrape_configs:
  - job_name: can-log-analyzer
    http_headers:
      X-API-Key: { files: [/etc/prometheus/can-log-analyzer.key] }
    static_configs:
      - targets: ["can-log-analyzer:8003"]
```

Two alerts to start with:

```yaml
- alert: ServerErrors
  expr: sum(rate(http_requests_total{job="can-log-analyzer",status=~"5.."}[5m])) > 0
  for: 5m
- alert: ServiceDown
  expr: up{job="can-log-analyzer"} == 0
  for: 2m
```

The figures describe one API process and start at zero when it restarts.

## Troubleshooting

| Symptom | Likely cause | Action |
|---|---|---|
| `POST /api/v1/dbc` returns 400 | DBC file is not valid UTF-8 or fails to parse | Check the error message; validate the file with `cantools dump <file>` locally |
| Run is `failed` with "no CAN data frame found" | Log format not detected / all lines rejected | Check the first lines match candump (`(ts) iface ID#DATA`) or CSV (`timestamp,id,dlc,data_hex`) |
| Run stays `pending` | The worker is not running, or is busy with older runs | `./entry.sh ps`, `./entry.sh logs worker` |
| Run is `failed` with "interrupted 3 times" | The worker was killed each time, usually for lack of memory | Give the worker more memory (about 15 times the size of the log) or split the log |
| Every frame reports `unknown_id` | Wrong DBC uploaded for this log, or IDs logged in decimal vs hex | Confirm the DBC matches the bus under test; CSV IDs are always parsed as hex |
| No `missing_message` findings expected but one appears | `missing_timeout_factor` too tight for a bursty bus, or the log genuinely has a gap | Increase `MISSING_MSG_TIMEOUT_FACTOR` / `missing_timeout_factor` request field |
| Bus-load percentage looks too low/high | Wrong `bitrate_bps` for the captured bus, or mixed standard/extended IDs | Pass the correct `bitrate_bps`; see [low-level-design.md](low-level-design.md#bit-cost-model) for the overhead model used |
| `/health/ready` returns 503 | Database down or credentials wrong | `./entry.sh logs db`; check `.env` |
| 401 on every call | Wrong key | Use `API_KEY` from `.env` in the `X-API-Key` header |

## Common procedures

**Analyze a new capture without the API:**
```bash
./entry.sh analyze --dbc path/to.dbc --log path/to/capture.log --bitrate 500000
```

**Re-run with a different bus-load window or missing-message sensitivity:**
```bash
./entry.sh analyze --dbc vehicle.dbc --log capture.log --window 0.1 --missing-timeout-factor 5
```

**Regenerate the demo dataset:**
```bash
./entry.sh generate --duration 30
```

**Rotate the API key:** update `API_KEY` in `.env`, run `./entry.sh restart`, update clients.

**Free disk space / reset history:** `DELETE /api/v1/runs/{id}` removes a run with its frames,
signals, findings and bus-load windows.

**Full reset (demo only):** `./entry.sh clean` removes containers *and* volumes.
