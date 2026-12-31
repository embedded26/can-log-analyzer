# Changelog

All notable changes are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Fixed
- `entry.sh` and the container start in a clone on Windows. Git changed the line endings of the scripts.

### Security
- The [OpenSSF Scorecard](https://scorecard.dev) rates the protection of this repository every week, and the README shows the result.
- The base image is pinned by its digest, so a build always starts from the same image. Dependabot updates it.

## [3.0.0] - 2026-12-30

### Added
- CI analyses a simulated vehicle log in the running service and expects each kind of fault to be
  found.
- `/metrics` in the Prometheus format, with the API key. Requests that crash are now logged and counted.
- CI scans the image for known vulnerabilities, checks the code for security mistakes and fails if test
  coverage drops. A release needs matching versions and a changelog section, and its image has a
  parts list (SBOM) and a build record.
- `./entry.sh backup` and `restore`, tested in CI. The command in the documentation could write a
  damaged file when it was run in a terminal.
- Logs are analysed by a separate `worker` process. Uploading a large one no longer depends on
  a request that stays open, and a run that was interrupted is started again.
- CAN FD frames with up to 64 data bytes are decoded, checked and counted in the bus load.
  `BUS_DATA_BITRATE_BPS` and `data_bitrate_bps` set the bit rate of their data phase.
- `DELETE /api/v1/runs/{id}`, and `limit` and `offset` for the list of runs.
- Findings, frames and bus-load samples name their interface; frames show `is_extended`, `is_fd`.
- A release workflow that builds and signs everything for a version and leaves a draft, which a person reads and publishes. It can be rehearsed.
- CodeQL and a check of new dependencies on every pull request.
- Issue forms, and release notes in `docs/releases/`.

### Changed
- Containers of this project run without extra Linux rights, and their logs are limited to 50 MB each.
- `X-Request-ID` is kept only if it has at most 64 letters, digits, dots, dashes or underscores.
- The image and CI use Python 3.15.
- `POST /api/v1/runs` returns 202 with a `pending` run. Poll the run until it is `completed` or
  `failed`. A log that cannot be analysed is a failed run with an `error`, not a 400.
- Bus load is computed for each interface, and the average is that of the busiest one.
- `MAX_UPLOAD_MB` is 50 by default. Analysis needs about a third of the memory it needed.
- A frame that breaks the length rules is skipped as `malformed`; `can_fd` is no longer a reason.
- The window for the bus load is at least 0.001 s. A smaller one gave an infinite load.

### Fixed
- Two workers that were both busy could take a new run from each other until it failed with "the analysis was
  interrupted 3 times".
- `./entry.sh setup` repeats an installation that was interrupted, and installs new package versions after an update.
- `./entry.sh seed` failed when the Python packages were not installed on the machine.
- The same message on two interfaces of one log no longer looks like counter breaks.
- NaN and infinity in a floating-point signal are reported as out of range instead of failing
  the run.
- Reading the signals of a page of frames, and deleting a run, no longer scans all signals.
- Ids of frames and signal values are 64-bit.
- A file with NUL characters gives a 400 instead of a 500.
- Another `API_PORT` in `.env` moved the port inside the container too, so nothing answered.
- Input that the service cannot use gets a clear 401, 413 or 422 instead of a 500: ids above 32 bits,
  text with NUL characters, NaN and infinity, API keys that are not ASCII.
- The size of a request body is limited before the key is checked.
- A database host that vanished is noticed after 15 seconds, also on an open connection.
- Findings are written while a log is read. With a DBC file that does not belong to the log, every frame
  is a finding, and all of them together could use up the memory of the worker.
- Long names and units in a DBC file made the analysis fail, and a long file name the upload.
- A time stamp too large for a number made the analysis fail; the line is now skipped and counted.

## [0.1.0] - 2026-12-28
First tagged release.

### Added
- `MAX_UPLOAD_MB` limits uploaded files (default 10).

### Changed
- Dependencies are locked with hashes, and the image is built on Python 3.13.
- CI also runs the tests and migrations on PostgreSQL, checks types and audits dependencies.
- Workflow actions are pinned to commits, and dependency updates arrive grouped.

### Fixed
- `./entry.sh analyze` works as documented.
- CAN FD, remote, error and unreadable log lines are skipped and counted instead of failing the run.
- Standard and extended CAN IDs with the same number are kept apart.
- Invalid options, oversized uploads and logs without usable frames return 4xx instead of 500.
- Creation timestamps are NOT NULL in the database, as the models already declared.

### Removed
- The Dependabot auto-merge workflow, which never started and held write access.

### Security
- The service no longer starts with a missing or placeholder `API_KEY`.
