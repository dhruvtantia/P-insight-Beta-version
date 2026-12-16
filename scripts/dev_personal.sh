#!/usr/bin/env bash
# Personal dev profile: API (8000) + durable worker + frontend (3000), synthetic identities only.
# Usage: scripts/dev_personal.sh start [--prices] | stop | status
#   --prices turns on the personal-use Yahoo Finance feed (this machine, synthetic tickers only).
# Logs and PIDs live in .local-runtime/dev-personal/ (git-ignored). Never put a real portfolio here.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
RUN="$ROOT/.local-runtime/dev-personal"
PY="$ROOT/backend/.venv/bin/python"
API_PORT=8000
WEB_PORT=3000

backend_env() {
  export DATABASE_URL="sqlite:///$RUN/dev.db"
  export APP_ENV=development LOCAL_DB_BOOTSTRAP=false
  export AUTH_ENABLED=true LOCAL_IDENTITY_ENABLED=true
  export SUPABASE_URL=http://identity.invalid PINSIGHT_SYNTHETIC_ONLY=true
  export FRONTEND_URL="http://localhost:$WEB_PORT"
  # Opt-in personal-use price feed (synthetic tickers only): scripts/dev_personal.sh start --prices
  if [[ "${PRICES:-0}" == 1 ]]; then
    export PERSONAL_LOCAL_FEED_ENABLED=true JOB_PROVIDER_MODE=personal PROVIDER_TIMEOUT_SECONDS=25 JOB_STAGE_TIMEOUT_SECONDS=60
  fi
}

pid_alive() { [[ -f "$1" ]] && while read -r p; do kill -0 "$p" 2>/dev/null && return 0; done <"$1"; return 1; }

# Launchers re-exec (python framework stub, next dev -> next-server), so the pid we
# launch is not always the pid that serves. Record every pid this script caused.
start_one() { # name, pattern-for-children, workdir, command...
  local name="$1" pattern="$2" dir="$3"; shift 3
  if pid_alive "$RUN/$name.pids"; then echo "$name already running"; return; fi
  local before; before="$(pgrep -f "$pattern" || true)"
  (cd "$dir" && exec nohup "$@" >"$RUN/$name.log" 2>&1 </dev/null) &
  local pid=$!
  sleep 4
  { echo "$pid"; comm -13 <(echo "$before" | sort) <(pgrep -f "$pattern" | sort) || true; } | sort -u >"$RUN/$name.pids"
  echo "$name started (pids $(tr '\n' ' ' <"$RUN/$name.pids")), log: $RUN/$name.log"
}

cmd_start() {
  if [[ ! -x "$PY" ]]; then
    echo "backend/.venv is missing. Create it first:" >&2
    echo "  python3.12 -m venv backend/.venv && backend/.venv/bin/pip install -r backend/requirements-bootstrap.txt -r backend/requirements-dev-lock.txt" >&2
    exit 1
  fi
  for port in "$API_PORT" "$WEB_PORT"; do
    if lsof -nP -iTCP:"$port" -sTCP:LISTEN >/dev/null 2>&1 && ! pid_alive "$RUN/api.pids" && ! pid_alive "$RUN/web.pids"; then
      echo "Port $port is already in use by something this script did not start. Stop it first." >&2
      exit 1
    fi
  done
  mkdir -p "$RUN"
  backend_env
  if [[ ! -f "$RUN/dev.db" ]]; then
    # The worker only runs on a migration-stamped database, so build it with Alembic (about a minute, first start only).
    echo "Creating the local database with Alembic (first start only)..."
    (cd "$ROOT/backend" && "$PY" -m alembic upgrade head >"$RUN/alembic.log" 2>&1) \
      || { rm -f "$RUN/dev.db"; echo "Migration failed, see $RUN/alembic.log" >&2; exit 1; }
  fi
  start_one api "uvicorn app.main:app --port $API_PORT" "$ROOT/backend" "$PY" -m uvicorn app.main:app --port "$API_PORT"
  start_one worker "app.jobs_worker" "$ROOT/backend" "$PY" -m app.jobs_worker
  NEXT_PUBLIC_API_URL="http://localhost:$API_PORT" NEXT_PUBLIC_LOCAL_IDENTITY_ENABLED=true \
    start_one web "next-server|next dev -p $WEB_PORT" "$ROOT/frontend" node_modules/.bin/next dev -p "$WEB_PORT"
  echo "Open http://localhost:$WEB_PORT/login (synthetic users only)"
}

cmd_stop() {
  for name in web worker api; do
    if [[ -f "$RUN/$name.pids" ]]; then
      while read -r p; do kill "$p" 2>/dev/null && echo "$name: stopped pid $p"; done <"$RUN/$name.pids"
      rm -f "$RUN/$name.pids"
    fi
  done
}

cmd_status() {
  for name in api worker web; do
    if pid_alive "$RUN/$name.pids"; then echo "$name: running (pids $(tr '\n' ' ' <"$RUN/$name.pids"))"; else echo "$name: stopped"; fi
  done
}

PRICES=0; [[ "${2:-}" == "--prices" ]] && PRICES=1
case "${1:-}" in
  start) cmd_start ;;
  stop) cmd_stop ;;
  status) cmd_status ;;
  *) echo "usage: $0 start [--prices] | stop | status" >&2; exit 2 ;;
esac
