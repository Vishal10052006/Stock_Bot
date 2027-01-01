#!/bin/bash
# ==============================================================================
# STOCK_BOT — Stop Daily Observation Scheduler Daemon Cleanly
# ==============================================================================
set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
cd "$REPO_ROOT"

RUNTIME_DIR="$REPO_ROOT/.stock_bot_runtime"
PID_FILE="$RUNTIME_DIR/daily_observation_scheduler.pid"

if [ ! -f "$PID_FILE" ]; then
    echo "No scheduler PID file found at $PID_FILE. Scheduler is not running."
    exit 0
fi

SCHED_PID=$(head -n 1 "$PID_FILE" 2>/dev/null || true)
if [ -z "$SCHED_PID" ] || ! kill -0 "$SCHED_PID" 2>/dev/null; then
    echo "Process $SCHED_PID not active. Removing stale PID file."
    rm -f "$PID_FILE"
    exit 0
fi

echo "Stopping Daily Observation Scheduler (PID: $SCHED_PID)..."
kill -SIGTERM "$SCHED_PID" 2>/dev/null || true

# Wait up to 5 seconds for clean exit
for i in {1..10}; do
    if ! kill -0 "$SCHED_PID" 2>/dev/null; then
        echo "Daily Observation Scheduler stopped cleanly."
        rm -f "$PID_FILE"
        exit 0
    fi
    sleep 0.5
done

# If still running, force terminate
if kill -0 "$SCHED_PID" 2>/dev/null; then
    echo "Process did not terminate within timeout; sending SIGKILL..."
    kill -SIGKILL "$SCHED_PID" 2>/dev/null || true
    rm -f "$PID_FILE"
fi

echo "Scheduler stopped."

