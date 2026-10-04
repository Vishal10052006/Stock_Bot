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
mkdir -p "$RUNTIME_ROOT/logs" "$RUNTIME_ROOT/pids" "$RUNTIME_ROOT/state"

MODE="${1:-paper}"
LOG_FILE="$RUNTIME_ROOT/logs/$MODE.log"
PID_FILE="$RUNTIME_ROOT/pids/$MODE.pid"

case "$MODE" in
shadow)
  CMD=(python main.py --mode shadow
    --symbol "${STOCK_BOT_SYMBOL:-RELIANCE}"
    --candles "${STOCK_BOT_SHADOW_CANDLES:-1}")
  ;;
paper)
  CMD=(python main.py --mode live-paper
    --symbol "${STOCK_BOT_SYMBOL:-RELIANCE}"
    --benchmark-symbol "${STOCK_BOT_BENCHMARK:-NIFTY50}"
    --model-artifact "${STOCK_BOT_MODEL_ARTIFACT:?Set STOCK_BOT_MODEL_ARTIFACT}"
    --model-sha256 "${STOCK_BOT_MODEL_SHA256:?Set STOCK_BOT_MODEL_SHA256}"
    --session-id "${STOCK_BOT_SESSION_ID:-LOCAL-PAPER-$(date +%Y%m%d-%H%M%S)}")
  ;;
review)
  SESSION_ID="${STOCK_BOT_SESSION_ID:-LOCAL-REVIEW}"
  SNAPSHOT="${STOCK_BOT_OPERATOR_SNAPSHOT:-$RUNTIME_ROOT/sessions/$SESSION_ID/operator_snapshot.json}"
  CMD=(python main.py --mode live-review
    --symbol "${STOCK_BOT_SYMBOL:?Set STOCK_BOT_SYMBOL}"
    --benchmark-symbol "${STOCK_BOT_BENCHMARK:?Set STOCK_BOT_BENCHMARK}"
    --model-artifact "${STOCK_BOT_MODEL_ARTIFACT:?Set STOCK_BOT_MODEL_ARTIFACT}"
    --model-sha256 "${STOCK_BOT_MODEL_SHA256:?Set STOCK_BOT_MODEL_SHA256}"
    --model-version "${STOCK_BOT_MODEL_VERSION:-phase9-logistic-v1}"
    --data-version "${STOCK_BOT_DATA_VERSION:-upstox-live-v1}"
    --feature-version "${STOCK_BOT_FEATURE_VERSION:-v1.0}"
    --operator-snapshot "$SNAPSHOT")
  if [[ -n "${STOCK_BOT_REVIEW_MAX_CANDLES:-}" && "${STOCK_BOT_REVIEW_MAX_CANDLES}" != "0" ]]; then
    CMD+=(--max-candles "${STOCK_BOT_REVIEW_MAX_CANDLES}")
  fi
  ;;
nse-scan)
  CMD=(python main.py --mode nse-scan
    --scan-top "${STOCK_BOT_SCAN_TOP:-20}")
  ;;
nse-review)
  SESSION_ID="${STOCK_BOT_SESSION_ID:-LOCAL-REVIEW}"
  SNAPSHOT="${STOCK_BOT_OPERATOR_SNAPSHOT:-$RUNTIME_ROOT/sessions/$SESSION_ID/operator_snapshot.json}"
  CMD=(python main.py --mode nse-review
    --benchmark-symbol "${STOCK_BOT_BENCHMARK:?Set STOCK_BOT_BENCHMARK}"
    --model-artifact "${STOCK_BOT_MODEL_ARTIFACT:?Set STOCK_BOT_MODEL_ARTIFACT}"
    --model-sha256 "${STOCK_BOT_MODEL_SHA256:?Set STOCK_BOT_MODEL_SHA256}"
    --model-version "${STOCK_BOT_MODEL_VERSION:-phase9-logistic-v1}"
    --data-version "${STOCK_BOT_DATA_VERSION:-upstox-live-v1}"
    --feature-version "${STOCK_BOT_FEATURE_VERSION:-v1.0}"
    --scan-top "${STOCK_BOT_SCAN_TOP:-20}"
    --operator-snapshot "$SNAPSHOT")
  if [[ -n "${STOCK_BOT_REVIEW_MAX_CANDLES:-}" && "${STOCK_BOT_REVIEW_MAX_CANDLES}" != "0" ]]; then
    CMD+=(--max-candles "${STOCK_BOT_REVIEW_MAX_CANDLES}")
  fi
  ;;
review-multi)
  SESSION_ID="${STOCK_BOT_SESSION_ID:-LOCAL-REVIEW}"
  SNAPSHOT="${STOCK_BOT_OPERATOR_SNAPSHOT:-$RUNTIME_ROOT/sessions/$SESSION_ID/operator_snapshot.json}"
  CMD=(python main.py --mode live-review-multi
    --symbols "${STOCK_BOT_WATCHLIST:?Set STOCK_BOT_WATCHLIST}"
    --benchmark-symbol "${STOCK_BOT_BENCHMARK:?Set STOCK_BOT_BENCHMARK}"
    --model-artifact "${STOCK_BOT_MODEL_ARTIFACT:?Set STOCK_BOT_MODEL_ARTIFACT}"
    --model-sha256 "${STOCK_BOT_MODEL_SHA256:?Set STOCK_BOT_MODEL_SHA256}"
    --model-version "${STOCK_BOT_MODEL_VERSION:-phase9-logistic-v1}"
    --data-version "${STOCK_BOT_DATA_VERSION:-upstox-live-v1}"
    --feature-version "${STOCK_BOT_FEATURE_VERSION:-v1.0}"
    --operator-snapshot "$SNAPSHOT")
  if [[ -n "${STOCK_BOT_REVIEW_MAX_CANDLES:-}" && "${STOCK_BOT_REVIEW_MAX_CANDLES}" != "0" ]]; then
    CMD+=(--max-candles "${STOCK_BOT_REVIEW_MAX_CANDLES}")
  fi
  ;;
*)
  echo 'Usage: $0 {shadow|paper|review|review-multi|nse-scan|nse-review}' >&2
  exit 2
  ;;
esac

if [[ -f "$PID_FILE" ]] && kill -0 "$(cat "$PID_FILE")" 2>/dev/null; then
  echo "already running: $(cat "$PID_FILE")"
  exit 0
fi

nohup "${CMD[@]}" >>"$LOG_FILE" 2>&1 &
PID=$!
echo "$PID" >"$PID_FILE"
sleep 1

if ! kill -0 "$PID" 2>/dev/null; then
  echo "failed; see $LOG_FILE" >&2
  rm -f "$PID_FILE"
  exit 1
fi

echo "Started $MODE PID=$PID log=$LOG_FILE"
if [[ "$MODE" == "review" || "$MODE" == "review-multi" || "$MODE" == "nse-review" ]]; then
  echo "Snapshot: ${STOCK_BOT_OPERATOR_SNAPSHOT:-$RUNTIME_ROOT/sessions/${STOCK_BOT_SESSION_ID:-LOCAL-REVIEW}/operator_snapshot.json}"
  echo "Start dashboard with: bash deploy_local/start_dashboard.sh"
fi
