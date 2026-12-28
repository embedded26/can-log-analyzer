# Changelog

All notable changes are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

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
