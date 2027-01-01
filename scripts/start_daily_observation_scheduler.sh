#!/bin/bash
# ==============================================================================
# STOCK_BOT — Start Daily Observation Scheduler Daemon
# ==============================================================================
set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
cd "$REPO_ROOT"

RUNTIME_DIR="$REPO_ROOT/.stock_bot_runtime"
LOG_DIR="$RUNTIME_DIR/logs"
PID_FILE="$RUNTIME_DIR/daily_observation_scheduler.pid"
LOG_FILE="$LOG_DIR/daily_observation_scheduler.log"

mkdir -p "$LOG_DIR"

if [ -f ".venv/bin/python" ]; then
    PYTHON_BIN=".venv/bin/python"
else
    PYTHON_BIN="python3"
fi

# Check if already running
if [ -f "$PID_FILE" ]; then
    EXISTING_PID=$(head -n 1 "$PID_FILE" 2>/dev/null || true)
    if [ -n "$EXISTING_PID" ] && kill -0 "$EXISTING_PID" 2>/dev/null; then
        echo "Daily Observation Scheduler is ALREADY RUNNING (PID: $EXISTING_PID)."
        "$PYTHON_BIN" scripts/run_daily_observation_scheduler.py --status
        exit 0
    fi
fi

echo "=========================================================="
echo "  STARTING STOCK_BOT DAILY OBSERVATION SCHEDULER"
echo "=========================================================="
echo "Timezone : Asia/Kolkata (IST)"
echo "Hours    : 09:15 – 15:30 IST (Official NSE Calendar)"
echo "Log File : $LOG_FILE"
echo "=========================================================="

nohup "$PYTHON_BIN" scripts/run_daily_observation_scheduler.py --daemon >> "$LOG_FILE" 2>&1 &
SCHED_PID=$!

sleep 1.5

if kill -0 "$SCHED_PID" 2>/dev/null; then
    echo "Daily Observation Scheduler STARTED successfully (PID: $SCHED_PID)."
    echo ""
    "$PYTHON_BIN" scripts/run_daily_observation_scheduler.py --status
else
    echo "ERROR: Scheduler process exited prematurely. Recent logs:"
    tail -n 20 "$LOG_FILE"
    exit 1
fi

