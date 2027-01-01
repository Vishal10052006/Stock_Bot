#!/bin/bash
# ==============================================================================
# STOCK_BOT — Install & Enable Production Observation Scheduler Systemd Service
# ==============================================================================
set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
SERVICE_SRC="$REPO_ROOT/systemd/stock-bot-scheduler.service"
SYSTEMD_SYSTEM_DIR="/etc/systemd/system"
SERVICE_NAME="stock-bot-scheduler.service"

echo "=================================================================="
echo " STOCK_BOT — INSTALL PRODUCTION SYSTEMD SERVICE"
echo "=================================================================="
echo "Source Unit : $SERVICE_SRC"
echo "Target Path : $SYSTEMD_SYSTEM_DIR/$SERVICE_NAME"
echo "=================================================================="

if [ ! -f "$SERVICE_SRC" ]; then
    echo "ERROR: Source unit file $SERVICE_SRC does not exist."
    exit 1
fi

# Verify unit syntax
if command -v systemd-analyze >/dev/null 2>&1; then
    echo "Validating systemd service unit syntax..."
    systemd-analyze verify "$SERVICE_SRC"
    echo "Unit syntax validation: PASS."
fi

# Check if running as root or have sudo
if [ "$EUID" -ne 0 ]; then
    SUDO="sudo"
else
    SUDO=""
fi

if command -v systemctl >/dev/null 2>&1; then
    if [ -w "$SYSTEMD_SYSTEM_DIR" ] || sudo -n true 2>/dev/null; then
        echo "Installing service unit to $SYSTEMD_SYSTEM_DIR/$SERVICE_NAME..."
        $SUDO cp "$SERVICE_SRC" "$SYSTEMD_SYSTEM_DIR/$SERVICE_NAME"
        $SUDO chmod 644 "$SYSTEMD_SYSTEM_DIR/$SERVICE_NAME"
        echo "Reloading systemd daemon..."
        $SUDO systemctl daemon-reload
        echo "Enabling service on host boot..."
        $SUDO systemctl enable "$SERVICE_NAME"
        echo "Service $SERVICE_NAME enabled successfully."
        echo "To start now: sudo systemctl start $SERVICE_NAME"
        echo "To view logs: journalctl -u $SERVICE_NAME -f"
    else
        echo "NOTE: System directory $SYSTEMD_SYSTEM_DIR requires root permissions."
        echo "Please execute with sudo: sudo bash scripts/install_systemd_service.sh"
    fi
else
    echo "systemctl not found on this system. Unit file preserved at $SERVICE_SRC."
fi

echo "=================================================================="
