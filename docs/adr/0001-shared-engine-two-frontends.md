# ADR-0001: One decode/fault-detection engine, shared by the CLI and the API

- Status: Accepted
- Date: 2026-12-01

## Context
Engineers need two very different ways to use the analyzer: a zero-infrastructure CLI
for ad-hoc or CI use, and a REST API backed by a database for storing and querying runs
over time. Implementing the decode and fault-detection logic twice would risk the two
front ends disagreeing on findings for the same input.

## Decision
All decode and fault-detection logic lives in `services/` as pure functions over plain
dataclasses (`RawFrame`, `DecodeResult`, `AnalysisResult`, ...), with no database or
HTTP dependency. `cli.py` and `api/routes/runs.py` both call `run_analysis()` and differ
only in where the input comes from (local files vs. an upload) and what happens to the
output (printed report vs. persisted rows).

## Consequences
- Positive: the CLI and the API can never disagree on findings for the same DBC+log.
- Positive: `services/` is trivially unit-testable without spinning up a database.
- Negative: the API persists every frame/signal, which is more storage than strictly
  needed for just the findings; acceptable because the message/signal browsing
  endpoints need that data anyway.
