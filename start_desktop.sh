#!/bin/bash
set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

PORT="${1:-8766}"

echo "=========================================================="
echo " Stopping any previous desktop server running on port $PORT..."
echo "=========================================================="
fuser -k "${PORT}/tcp" 2>/dev/null || pkill -f "desktop/server.py" 2>/dev/null || true
sleep 1

if [ -f ".venv/bin/python" ]; then
    PYTHON_BIN=".venv/bin/python"
else
    PYTHON_BIN="python3"
fi

echo "=========================================================="
echo " Launching Updated Jarvis Desktop Server on port $PORT..."
echo "=========================================================="
exec "$PYTHON_BIN" desktop/server.py --port "$PORT"

