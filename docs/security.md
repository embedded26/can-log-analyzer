# Security Considerations

The analyzer ingests arbitrary user-supplied DBC and log files, so its main attack
surface is untrusted file parsing, not a live network protocol.

## Threat model (STRIDE summary)

| Threat | Example | Mitigation |
|---|---|---|
| Spoofing | Unauthenticated client uploads files or reads findings | API key on all `/api/v1` routes, constant-time compare |
| Tampering | Modified DBC/log content causing wrong findings | Content is stored verbatim and re-parsed deterministically; unusable lines are skipped and counted, never repaired |
| Repudiation | Unknown who uploaded a given run | Request log with request id, method, path, status |
| Information disclosure | Stack traces leak internals | Generic 500 body; details only in server logs |
| Denial of service | Very large log upload, or a crafted DBC that explodes parsing | `cantools` parse errors are caught and turned into 400s; uploads over `MAX_UPLOAD_MB` get a 413; logs are analysed outside the request, and a log that keeps killing the worker is given up after 3 attempts; the number of bus-load windows is capped; findings/messages queries are paginated (`limit`/`offset`) |
| Elevation of privilege | n/a | The analyzer never writes to a CAN bus or any external system; it only reads uploaded files |

## Built-in controls

- Secrets only via environment; `.env` is git-ignored and generated with random values.
- Container runs as a non-root user; minimal `python:slim` base; multi-stage build.
- Uploaded DBC/log content must decode as UTF-8 text; malformed DBC/log input raises a
  typed parse error (`DbcParseError`/`LogParseError`) turned into a 400, never a 500.
- `MAX_UPLOAD_MB` limits what is analysed. The web framework has received the request by
  then and written it to a temporary file, so limit it at the proxy as well.
- SQL access only through SQLAlchemy (parameterised queries).
- Dependabot updates for pip packages, actions and base images.

## Hardening checklist for production

- [ ] Generate a long `API_KEY` (`openssl rand -hex 32`) and rotate it periodically.
- [ ] Terminate TLS at a reverse proxy; do not expose port 8003 directly.
- [ ] Restrict PostgreSQL to the compose network (no published port).
- [ ] Set a maximum request size at the reverse proxy, so that oversized uploads are
      refused before they reach the disk.
- [ ] Enable log shipping and alert on repeated 401 responses.
- [ ] Back up the database and test restores.

## Data handling note

DBC files and CAN logs can reveal proprietary signal names, scaling and vehicle/machine
behaviour. Treat uploaded files and stored analysis runs as confidential to the
uploading team; the API has no multi-tenant isolation beyond the single shared API key,
so deploy one instance per team/project if isolation is required.
