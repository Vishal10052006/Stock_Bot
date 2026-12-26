#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PYTHON_BIN="${REPO_ROOT}/.venv/bin/python"
DAEMON_SCRIPT="${REPO_ROOT}/scripts/run_autonomous_learning_daemon.py"
SERVICE_DIR="${HOME}/.config/systemd/user"
SERVICE_FILE="${SERVICE_DIR}/stock-bot-learning.service"

mkdir -p "${SERVICE_DIR}"

cat > "${SERVICE_FILE}" <<EOF
[Unit]
Description=Stock_Bot Autonomous Backtesting & Learning Daemon (Observation Only)
After=network-online.target

[Service]
Type=simple
WorkingDirectory=${REPO_ROOT}
Environment=STOCK_BOT_LIVE_BROKER_ENABLED=false
Environment=PYTHONPATH=${REPO_ROOT}
ExecStart=${PYTHON_BIN} ${DAEMON_SCRIPT} --interval 900
Restart=on-failure
RestartSec=15

[Install]
WantedBy=default.target
EOF

systemctl --user daemon-reload
systemctl --user enable --now stock-bot-learning.service
echo "Installed and started stock-bot-learning.service (runs automatically whenever your laptop is on)."
