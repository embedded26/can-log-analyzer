# API Reference

Interactive OpenAPI docs are served at `/docs` (Swagger UI) and `/redoc`.

## Authentication

All `/api/v1/*` endpoints require the header `X-API-Key: <API_KEY>`.
Health endpoints are public. A missing or wrong key returns `401`.

## Endpoints

| Method | Path | Description |
|---|---|---|
| GET | `/health/live` | Process is running |
| GET | `/health/ready` | Database reachable (503 otherwise) |
| GET | `/metrics` | Request counts, durations and process figures in the Prometheus format; needs the API key |
| GET | `/api/v1/dbc` | List uploaded DBC files |
| POST | `/api/v1/dbc` | Upload a DBC file (multipart `file`) |
| GET | `/api/v1/dbc/{id}` | Get a DBC file with its full message/signal catalogue |
| GET | `/api/v1/runs?limit&offset` | List analysis runs, newest first |
| POST | `/api/v1/runs` | Accept a log for analysis against a stored DBC; returns 202 |
| GET | `/api/v1/runs/{id}` | Get the run and its `status` |
| DELETE | `/api/v1/runs/{id}` | Delete a run with all its results (409 while it is analysed) |
| GET | `/api/v1/runs/{id}/summary` | Finding counts by severity/category, bus-load stats |
| GET | `/api/v1/runs/{id}/messages?can_id&message_name&decode_status&limit&offset` | Decoded frames with their signal values |
| GET | `/api/v1/runs/{id}/findings?severity&category&can_id&limit&offset` | Fault-detection findings |
| GET | `/api/v1/runs/{id}/bus-load` | Bus-load %-utilisation time series |

## Examples

Upload a DBC file:

```bash
curl -X POST http://localhost:8003/api/v1/dbc \
  -H "X-API-Key: $API_KEY" \
  -F "file=@scripts/sample_vehicle.dbc"
```

```json
{"id":1,"name":"sample_vehicle.dbc","filename":"sample_vehicle.dbc",
 "message_count":8,"uploaded_at":"2026-12-01T00:00:00Z"}
```

Upload a log for analysis:

```bash
curl -X POST http://localhost:8003/api/v1/runs \
  -H "X-API-Key: $API_KEY" \
  -F "dbc_id=1" -F "name=overnight capture" -F "log_format=candump" \
  -F "log_file=@scripts/generated/demo.candump.log"
```

```json
{"id":1,"name":"overnight capture","dbc_id":1,"log_filename":"demo.candump.log",
 "bitrate_bps":500000,"status":"pending","total_frames":0,"skipped_lines":{},"duration_s":0.0,
 "avg_bus_load_pct":0.0,"data_bitrate_bps":2000000,"error":null,"created_at":"...",
 "finished_at":null}
```

The worker analyses runs in order. Poll `GET /api/v1/runs/{id}` until `status` is `completed` or
`failed`; a failed run says why in `error`. Until then the run has no results.

Query critical findings only:

```bash
curl -G http://localhost:8003/api/v1/runs/1/findings \
  -H "X-API-Key: $API_KEY" --data-urlencode "severity=critical"
```

Bus-load time series:

```bash
curl http://localhost:8003/api/v1/runs/1/bus-load -H "X-API-Key: $API_KEY"
```

## Request fields (`POST /api/v1/runs`, multipart form)

| Field | Required | Default | Description |
|---|---|---|---|
| `dbc_id` | yes | - | id of a previously uploaded DBC file |
| `log_file` | yes | - | the log file to ingest |
| `name` | no | `analysis run` | human-readable label |
| `log_format` | no | `auto` | `auto`, `candump` or `csv` |
| `bitrate_bps` | no | `BUS_BITRATE_BPS` setting | nominal bus bitrate for the load calculation |
| `data_bitrate_bps` | no | `BUS_DATA_BITRATE_BPS` setting | bitrate of the data phase of CAN FD frames that switch to it |
| `window_s` | no | `BUS_LOAD_WINDOW_S` setting | bus-load sample window size in seconds |
| `missing_timeout_factor` | no | `MISSING_MSG_TIMEOUT_FACTOR` setting | silence multiple of nominal period that trips a missing-message finding |

### Skipped lines

Lines that do not hold a CAN data frame do not fail the run. They are left out of
the analysis, including bus load, and counted in `skipped_lines` of the run and its summary:

| Reason | Line |
|---|---|
| `remote` | Remote frame (no data) |
| `error_frame` | SocketCAN error frame |
| `malformed` | Anything else that cannot be read, such as a line cut off in the middle or a length that CAN does not have |

An ID written with 8 hexadecimal digits in a candump log is an extended (29-bit) ID, even if
its value is low. In CSV logs, IDs above `0x7FF` are extended.

CAN FD frames are written as `ID##<flags><data>` in candump logs. A CSV row counts as CAN FD if
it holds more than 8 data bytes; its `dlc` may be the length in bytes or the 4-bit code. CSV does
not say whether the bit rate was switched, so the whole frame is counted at the nominal rate.

## Validation rules

| Field | Rule |
|---|---|
| DBC/log file upload | must be UTF-8 text |
| `dbc_id` | must reference an existing, previously uploaded DBC |
| `log_format` | one of `auto`, `candump`, `csv` |
| `bitrate_bps` | 1 to 1000000 |
| `data_bitrate_bps` | 1 to 8000000 |
| `window_s` | above 0, and large enough to split the log into fewer than 1000000 windows |
| `missing_timeout_factor` | above 1 |
| log file | must contain at least one CAN data frame (otherwise the run fails) |
| DBC/log file size | at most `MAX_UPLOAD_MB` (default 50) |

## Errors

| Status | Meaning |
|---|---|
| 400 | Malformed DBC file, or an upload that is not text |
| 401 | Missing or invalid API key |
| 404 | DBC file or analysis run not found |
| 409 | The run is being analysed and cannot be deleted yet |
| 413 | Uploaded file is larger than `MAX_UPLOAD_MB` |
| 422 | Validation error (body lists failing fields) |
| 500 | Unexpected error (details only in server logs) |
| 503 | `/health/ready` when the database is unreachable |

## Finding categories and severities

| Category | Default severity | Meaning |
|---|---|---|
| `dlc_mismatch` | warning | Frame DLC does not match the DBC-defined length |
| `unknown_id` | info | CAN ID present in the log but not defined in the DBC |
| `out_of_range` | critical | Decoded signal value outside its DBC min/max, or not a number |
| `missing_message` | critical | Periodic message silent beyond `factor x nominal_period` |
| `counter_break` | warning | Rolling counter did not increment by 1 (mod 16) |
| `checksum_fail` | critical | Computed checksum does not match the transmitted byte |
