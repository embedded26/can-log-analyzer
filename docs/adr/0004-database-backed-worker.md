# ADR-0004: Background worker with the database as its queue

- Status: Accepted
- Date: 2026-12-29

## Context
Logs were analysed inside the upload request. A capture of an hour takes minutes, longer than
most proxies and clients wait, and a restart of the API lost the work. Memory use also hit the
process that answers all other requests.

## Decision
The API stores the compressed log with a `pending` run and returns 202. A separate process takes
runs from the `analysis_runs` table with `SELECT ... FOR UPDATE SKIP LOCKED` and holds the row lock
while it works. All results are committed together.

## Consequences
- Positive: no message broker to run, secure and back up.
- Positive: the lock disappears with the connection, so a run of a dead worker is found without
  timeouts, and two workers never analyse the same run.
- Positive: a run is visible either without results or with all of them.
- Negative: clients have to poll, and `POST /api/v1/runs` no longer returns the results. This is a
  breaking change of the API.
- Negative: one long transaction per run. PostgreSQL cannot remove old row versions in any table
  meanwhile, which does not matter at the size of these logs.
- Negative: an upload is stored in the database until its run has ended.
