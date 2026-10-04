#!/usr/bin/env bash
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
if [[ -f .env ]]; then
  set -a
  # shellcheck disable=SC1091
  source .env
  set +a
fi
[[ -f .venv/bin/activate ]] && source .venv/bin/activate

RUNTIME_ROOT="${STOCK_BOT_RUNTIME_ROOT:-.stock_bot_runtime}"
SESSION_ID="${STOCK_BOT_SESSION_ID:-LOCAL-REVIEW}"
HOST="${STOCK_BOT_DASHBOARD_HOST:-127.0.0.1}"
PORT="${STOCK_BOT_DASHBOARD_PORT:-8765}"
SNAPSHOT="${STOCK_BOT_OPERATOR_SNAPSHOT:-$RUNTIME_ROOT/sessions/$SESSION_ID/operator_snapshot.json}"
JOURNAL="${STOCK_BOT_MANUAL_REVIEW_JOURNAL:-$RUNTIME_ROOT/sessions/$SESSION_ID/manual_review.jsonl}"
LOG_FILE="$RUNTIME_ROOT/logs/dashboard.log"
PID_FILE="$RUNTIME_ROOT/pids/dashboard.pid"

mkdir -p "$RUNTIME_ROOT/logs" "$RUNTIME_ROOT/pids" "$(dirname "$SNAPSHOT")" "$(dirname "$JOURNAL")"

if [[ ! -f "$SNAPSHOT" ]]; then
  echo "Dashboard blocked: V1 operator snapshot does not exist:"
  echo "  $SNAPSHOT"
  echo
  echo "Start the V1 review runtime first:"
  echo "  bash deploy_local/start.sh review"
  exit 1
fi

if [[ -f "$PID_FILE" ]] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
  echo "Dashboard already running: PID=$(cat "$PID_FILE")"
  echo "Dashboard: http://$HOST:$PORT/"
  exit 0
fi

CMD=(
  python -m dashboard.server
  --snapshot-path "$SNAPSHOT"
  --journal-path "$JOURNAL"
  --host "$HOST"
  --port "$PORT"
)

nohup "${CMD[@]}" >"$LOG_FILE" 2>&1 &
PID=$!
echo "$PID" >"$PID_FILE"

sleep 1
if ! kill -0 "$PID" 2>/dev/null; then
  echo "Dashboard failed to start; see $LOG_FILE" >&2
  rm -f "$PID_FILE"
  exit 1
fi

echo "V1 local dashboard started"
echo "Dashboard: http://$HOST:$PORT/"
echo "Snapshot : $SNAPSHOT"
echo "Journal  : $JOURNAL"
echo "PID      : $PID"
