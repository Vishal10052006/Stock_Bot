#!/bin/bash
set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

PORT="${1:-8766}"
INTERVAL="${2:-5.0}"

if [ -f ".venv/bin/python" ]; then
    PYTHON_BIN=".venv/bin/python"
else
    PYTHON_BIN="python3"
fi

echo "=========================================================="
echo "  STOCK_BOT JARVIS — UNIFIED FULL-SYSTEM LAUNCHER"
echo "=========================================================="
echo "Safety: STOCK_BOT_LIVE_BROKER_ENABLED=false (OBSERVATION ONLY)"
echo "Port  : $PORT"
echo "Feed  : Every ${INTERVAL}s cadence"
echo "=========================================================="

# 1. Run Preflight Safety Diagnostics (Observation / Paper mode)
"$PYTHON_BIN" scripts/preflight_session_readiness.py --allow-observation

# 1b. Check Automatic Daily Observation Scheduler Status
echo ""
echo "Daily Controlled Observation Schedule:"
"$PYTHON_BIN" scripts/run_daily_observation_scheduler.py || true

echo ""
echo "Stopping any existing processes on port $PORT..."
fuser -k "${PORT}/tcp" 2>/dev/null || pkill -f "desktop/server.py" 2>/dev/null || true
pkill -f "scripts/publish_live_review_snapshot.py" 2>/dev/null || true
sleep 1

# Graceful shutdown trap
cleanup() {
    echo ""
    echo "=========================================================="
    echo " Shutting down STOCK_BOT JARVIS unified stack..."
    echo "=========================================================="
    if [ -n "$PUB_PID" ] && kill -0 "$PUB_PID" 2>/dev/null; then
        kill "$PUB_PID" 2>/dev/null || true
    fi
    if [ -n "$SERVER_PID" ] && kill -0 "$SERVER_PID" 2>/dev/null; then
        kill "$SERVER_PID" 2>/dev/null || true
    fi
    fuser -k "${PORT}/tcp" 2>/dev/null || true
    echo "All services stopped cleanly."
    exit 0
}

trap cleanup SIGINT SIGTERM EXIT

# 2. Start Live Snapshot Publisher in Background
echo "Launching Live Snapshot Publisher (Upstox Feed)..."
"$PYTHON_BIN" scripts/publish_live_review_snapshot.py --continuous --interval "$INTERVAL" &
PUB_PID=$!

sleep 1

# 3. Start Desktop Server
echo "Launching Jarvis Desktop Server on http://127.0.0.1:$PORT..."
"$PYTHON_BIN" desktop/server.py --port "$PORT" &
SERVER_PID=$!

# Auto-open desktop browser if running inside a GUI desktop environment
if [ -n "$DISPLAY" ] || [ -n "$WAYLAND_DISPLAY" ]; then
    (sleep 1.5 && (xdg-open "http://127.0.0.1:$PORT/" || firefox "http://127.0.0.1:$PORT/") 2>/dev/null || true) &
fi

echo ""
echo "=========================================================="
echo " STOCK_BOT JARVIS is ONLINE and STREAMING LIVE DATA"
echo " Dashboard UI: http://127.0.0.1:$PORT/"
echo " Press Ctrl+C to cleanly stop all services."
echo "=========================================================="

wait "$SERVER_PID"

