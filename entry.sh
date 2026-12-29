#!/usr/bin/env bash
# Single entry point for can-log-analyzer.
# Usage: ./entry.sh <command>   (run ./entry.sh help for the list)
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"
COMPOSE="docker compose"
VENV="$ROOT/.venv"

log()  { printf '\033[1;34m[entry]\033[0m %s\n' "$*"; }
die()  { printf '\033[1;31m[error]\033[0m %s\n' "$*" >&2; exit 1; }

ensure_env() {
  if [[ ! -f .env ]]; then
    cp .env.example .env
    local key; key="$(python3 -c 'import secrets;print(secrets.token_hex(32))')"
    local pw;  pw="$(python3 -c 'import secrets;print(secrets.token_urlsafe(18))')"
    sed -i.bak "s/^API_KEY=.*/API_KEY=$key/; s/change-me/$pw/g" .env && rm -f .env.bak
    log "Created .env with generated secrets"
  fi
}

ensure_venv() {
  # The copy of the package list is written last, so an install that was interrupted
  # or is out of date is repeated.
  local installed="$VENV/requirements-dev.txt"
  if ! cmp -s requirements-dev.txt "$installed"; then
    log "Installing Python packages into .venv"
    python3 -m venv "$VENV"
    "$VENV/bin/pip" install -q --upgrade pip
    "$VENV/bin/pip" install -q -r requirements-dev.txt
    cp requirements-dev.txt "$installed"
  fi
  # shellcheck disable=SC1091
  source "$VENV/bin/activate"
}

cmd_help() {
  cat <<'EOF'
Usage: ./entry.sh <command>

Setup
  setup        Create .env (with generated secrets) and a local virtualenv
  build        Build Docker images

Run (Docker)
  up           Start the full stack in the background
  down         Stop the stack
  restart      Restart the stack
  logs         Follow logs (optionally: ./entry.sh logs <service>)
  ps           Show container status
  migrate      Apply database migrations inside the api container
  health       Query the API health endpoints
  generate     Generate a synthetic DBC and candump/CSV log for demos
  analyze      Run CLI analysis directly against a log+DBC pair (no DB/API needed)
  seed         Upload the demo DBC+log through the running API

Develop (local)
  dev          Run the API and the worker locally with auto-reload of the API (SQLite)
  test         Run the test suite with coverage
  lint         Run ruff lint, format checks and mypy
  format       Auto-format the code
  lock         Regenerate the pinned requirements*.txt from requirements*.in (needs uv)

Maintenance
  backup       Write the database to a file (optionally: ./entry.sh backup <file>)
  restore      Replace the database with a backup: ./entry.sh restore <file>
  clean        Stop the stack and remove volumes, caches and the virtualenv
EOF
}

cmd_setup()   { ensure_env; ensure_venv; log "Setup complete"; }
cmd_build()   { ensure_env; $COMPOSE build; }
cmd_up()      { ensure_env; $COMPOSE up -d --build; log "API: http://localhost:${API_PORT:-8003}/docs"; }
cmd_down()    { $COMPOSE down; }
cmd_restart() { $COMPOSE restart; }
cmd_logs()    { $COMPOSE logs -f "$@"; }
cmd_ps()      { $COMPOSE ps; }
cmd_migrate() { $COMPOSE exec api alembic upgrade head; }
cmd_backup() {
  local file; file="${1:-backups/$(date +%Y-%m-%d_%H%M%S).dump}"
  mkdir -p "$(dirname "$file")"
  # -T: with a terminal attached, Docker changes bytes of the output and the backup is useless.
  $COMPOSE exec -T db sh -c 'pg_dump -U "$POSTGRES_USER" -Fc "$POSTGRES_DB"' > "$file.part"
  $COMPOSE exec -T db pg_restore --list < "$file.part" > /dev/null || die "The backup cannot be read"
  mv "$file.part" "$file"
  log "Backup written to $file"
}
# Loads the backup beside the current database and swaps the two only when that has worked.
cmd_restore() {
  local file="${1:-}"
  [[ -f "$file" ]] || die "Usage: ./entry.sh restore <file>"
  ensure_env
  $COMPOSE stop
  $COMPOSE up -d --wait db
  $COMPOSE exec -T db sh -c '
    set -eu
    dropdb -U "$POSTGRES_USER" --if-exists restoring
    createdb -U "$POSTGRES_USER" restoring
    pg_restore -U "$POSTGRES_USER" -d restoring --exit-on-error --no-owner' < "$file"
  local kept; kept="before_restore_$(date +%Y%m%d_%H%M%S)"
  $COMPOSE exec -T -e KEPT="$kept" db sh -c '
    set -eu
    psql -U "$POSTGRES_USER" -d restoring -v ON_ERROR_STOP=1 -qc "SELECT 1 FROM alembic_version" > /dev/null
    psql -U "$POSTGRES_USER" -d postgres -v ON_ERROR_STOP=1 -q \
      -c "ALTER DATABASE \"$POSTGRES_DB\" RENAME TO $KEPT" \
      -c "ALTER DATABASE restoring RENAME TO \"$POSTGRES_DB\""'
  $COMPOSE up -d   # the api applies newer migrations, if there are any
  log "Restored. The previous data is still in database $kept. When you no longer need it:"
  log "  docker compose exec db sh -c 'dropdb -U \"\$POSTGRES_USER\" $kept'"
}
cmd_health()  {
  local port; port="$(grep -E '^API_PORT=' .env 2>/dev/null | cut -d= -f2)"; port="${port:-8003}"
  curl -fsS "http://localhost:$port/health/live" && echo
  curl -fsS "http://localhost:$port/health/ready" && echo
}
cmd_dev() {
  ensure_env; ensure_venv
  export DATABASE_URL="sqlite:///./dev.db" PYTHONPATH="$ROOT/src"
  alembic upgrade head
  python3 -m can_analyzer.worker &
  trap "kill $!" EXIT
  uvicorn can_analyzer.main:app --reload --port 8003
}
cmd_test() {
  ensure_venv
  mkdir -p reports
  PYTHONPATH="$ROOT/src" pytest --cov=src/can_analyzer --cov-report=term-missing \
    --cov-report=xml:reports/coverage.xml --junitxml=reports/junit.xml "$@"
}
cmd_lint()   { ensure_venv; ruff check src tests scripts; ruff format --check src tests scripts; mypy; }
cmd_lock() {
  command -v uv >/dev/null || die "uv is required: https://docs.astral.sh/uv/"
  local f; for f in requirements requirements-dev; do
    uv pip compile --quiet --universal --python-version 3.11 --generate-hashes "$f.in" -o "$f.txt" "$@"
  done
}
cmd_format() { ensure_venv; ruff check --fix src tests scripts; ruff format src tests scripts; }
cmd_clean()  {
  $COMPOSE down -v --remove-orphans 2>/dev/null || true
  rm -rf .venv .pytest_cache .ruff_cache reports dev.db
  find . -name __pycache__ -type d -prune -exec rm -rf {} +
  log "Clean complete"
}
cmd_generate() { ensure_venv; PYTHONPATH="$ROOT/src" python3 scripts/generate_synthetic_log.py "$@"; }
cmd_analyze()  { ensure_venv; PYTHONPATH="$ROOT/src" python3 -m can_analyzer.cli analyze "$@"; }
cmd_seed()     { ensure_env; ensure_venv; local port key; port="$(grep -E '^API_PORT=' .env | cut -d= -f2)"; key="$(grep -E '^API_KEY=' .env | cut -d= -f2)"; API_URL="http://localhost:${port:-8003}" API_KEY="$key" python3 scripts/seed_demo.py; }

main() {
  local cmd="${1:-help}"; shift || true
  if declare -F "cmd_$cmd" >/dev/null; then
    "cmd_$cmd" "$@"
  else
    cmd_help; die "Unknown command: $cmd"
  fi
}
main "$@"
