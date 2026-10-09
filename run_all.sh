#!/usr/bin/env bash
# STOCK_BOT local validation + observation runner.
# Usage: ./run_all.sh [--skip-tests]
# Live broker execution is never enabled by this script.

set -uo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"
MODE="${1:-full}"
if [[ "$MODE" != "full" && "$MODE" != "--skip-tests" ]]; then
  echo "Usage: $0 [--skip-tests]" >&2
  exit 64
fi

PYTHON="${PYTHON:-}"
if [[ -z "$PYTHON" && -x "$ROOT/.venv/bin/python" ]]; then PYTHON="$ROOT/.venv/bin/python"; fi
PYTHON="${PYTHON:-python3}"
if ! command -v "$PYTHON" >/dev/null 2>&1; then echo "FAIL: Python executable not found: $PYTHON" >&2; exit 127; fi

STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
RUN_DIR="$ROOT/artifacts/auto_run"
mkdir -p "$RUN_DIR"
LOG="$RUN_DIR/run_${STAMP}.log"
STATUS="$RUN_DIR/status_${STAMP}.json"
LOCK_DIR="$ROOT/.stock_bot_run.lock"
if ! mkdir "$LOCK_DIR" 2>/dev/null; then echo "BLOCKED: another STOCK_BOT run owns $LOCK_DIR" >&2; exit 3; fi
cleanup() { rmdir "$LOCK_DIR" 2>/dev/null || true; }
trap cleanup EXIT INT TERM
exec > >(tee -a "$LOG") 2>&1

# Read only a strict allow-list from local dotenv files without sourcing or
# executing shell code. Existing process environment always wins.
load_local_env() {
  local env_file="$1" key value
  [[ -f "$env_file" ]] || return 0
  while IFS='=' read -r key value || [[ -n "${key:-}" ]]; do
    key="${key//="$STATUS" STOCK_BOT_RUN_TIMESTAMP="$STAMP" STOCK_BOT_RUN_MODE="$MODE"
"$PYTHON" - <<'PY'
import json, os
from pathlib import Path
p = Path(os.environ["STOCK_BOT_RUN_STATUS"])
p.write_text(json.dumps({
    "timestamp_utc": os.environ["STOCK_BOT_RUN_TIMESTAMP"],
    "mode": os.environ["STOCK_BOT_RUN_MODE"],
    "status": "RUNNING",
    "live_broker_execution": "LOCKED",
    "stages": []
}, indent=2) + "\n", encoding="utf-8")
PY

record_stage() {
  "$PYTHON" - "$STATUS" "$1" "$2" "$3" <<'PY'
import json, sys
from pathlib import Path
path, name, status, detail = sys.argv[1:]
data = json.loads(Path(path).read_text(encoding="utf-8"))
data["stages"].append({"name": name, "status": status, "detail": detail})
Path(path).write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
PY
}

FAILURES=0
WARNINGS=0
BLOCKED=0
run_required() {
  local name="$1"; shift
  echo; echo ">>> $name"
  if "$@"; then record_stage "$name" "PASS" "Command completed successfully"
  else local rc=$?; record_stage "$name" "FAIL" "Command exited with code $rc"; FAILURES=$((FAILURES + 1)); fi
}
run_optional() {
  local name="$1"; shift
  echo; echo ">>> $name"
  if "$@"; then record_stage "$name" "PASS" "Command completed successfully"
  else local rc=$?; record_stage "$name" "WARN" "Command exited with code $rc"; WARNINGS=$((WARNINGS + 1)); fi
}
record_blocked() {
  echo "BLOCKED: $1"
  record_stage "$2" "BLOCKED" "$1"
  BLOCKED=$((BLOCKED + 1))
}

echo "STOCK_BOT AUTOMATION | UTC=$STAMP | MODE=$MODE | LIVE_BROKER=LOCKED"
PY_VERSION="$("$PYTHON" --version 2>&1)"
echo "Python: $PY_VERSION"
record_stage "python-environment" "PASS" "$PY_VERSION"

if [[ "$MODE" != "--skip-tests" ]]; then
  run_required "unit-regression" "$PYTHON" -m pytest -m "not integration"
  echo; echo ">>> integration-tests"
  "$PYTHON" -m pytest -m integration
  TEST_RC=$?
  if [[ $TEST_RC -eq 0 ]]; then record_stage "integration-tests" "PASS" "Integration tests completed"
  elif [[ $TEST_RC -eq 5 ]]; then record_stage "integration-tests" "WARN" "No integration tests were collected"; WARNINGS=$((WARNINGS + 1))
  else record_stage "integration-tests" "WARN" "Integration tests unavailable or failed (exit $TEST_RC)"; WARNINGS=$((WARNINGS + 1)); fi
else
  record_stage "unit-regression" "SKIPPED" "Explicit --skip-tests requested"
  record_stage "integration-tests" "SKIPPED" "Explicit --skip-tests requested"
fi

echo; echo ">>> readiness-check"
"$PYTHON" main.py --mode readiness
READY_RC=$?
if [[ $READY_RC -eq 0 ]]; then record_stage "readiness-check" "PASS" "All readiness gates passed"
else record_stage "readiness-check" "BLOCKED" "Fail-closed readiness gate returned exit $READY_RC; live trading remains locked"; BLOCKED=$((BLOCKED + 1)); fi

# Presence-only check: never print or persist credential values.
HAS_UPSTOX=0
if [[ -n "${UPSTOX_ACCESS_TOKEN:-}" || -n "${UPSTOX_API_KEY:-}" ]]; then HAS_UPSTOX=1; fi
if [[ $HAS_UPSTOX -eq 1 ]]; then
  run_optional "nse-observation-scan" "$PYTHON" main.py --mode nse-scan --scan-top "${STOCK_BOT_SCAN_TOP:-20}"
else
  record_blocked "Neither UPSTOX_ACCESS_TOKEN nor UPSTOX_API_KEY is set; authenticated quote scan was not attempted." "nse-observation-scan"
fi

# Review requires an existing model plus explicit data/feature contracts.
# This runner never trains, guesses, or fabricates a model artifact.
MODEL_ARTIFACT="${STOCK_BOT_MODEL_ARTIFACT:-}"
DATA_VERSION="${STOCK_BOT_DATA_VERSION:-}"
FEATURE_VERSION="${STOCK_BOT_FEATURE_VERSION:-}"
MODEL_VERSION="${STOCK_BOT_MODEL_VERSION:-phase9-logistic-v1}"
if [[ $HAS_UPSTOX -eq 1 ]]; then
  if [[ -n "$MODEL_ARTIFACT" && -f "$MODEL_ARTIFACT" && -n "$DATA_VERSION" && -n "$FEATURE_VERSION" ]]; then
    MODEL_SHA256="${STOCK_BOT_MODEL_SHA256:-}"
    if [[ -z "$MODEL_SHA256" ]]; then MODEL_SHA256="$(sha256sum "$MODEL_ARTIFACT" | awk '{print $1}')"; fi
    REVIEW_ARGS=(--mode nse-review --scan-top "${STOCK_BOT_SCAN_TOP:-20}" --model-artifact "$MODEL_ARTIFACT" --model-sha256 "$MODEL_SHA256" --model-version "$MODEL_VERSION" --data-version "$DATA_VERSION" --feature-version "$FEATURE_VERSION")
    if [[ -n "${STOCK_BOT_OPERATOR_SNAPSHOT:-}" ]]; then REVIEW_ARGS+=(--operator-snapshot "$STOCK_BOT_OPERATOR_SNAPSHOT"); fi
    if [[ -n "${STOCK_BOT_PORTFOLIO_SNAPSHOT:-}" ]]; then REVIEW_ARGS+=(--portfolio-snapshot "$STOCK_BOT_PORTFOLIO_SNAPSHOT"); fi
    run_optional "nse-manual-review" "$PYTHON" main.py "${REVIEW_ARGS[@]}"
  else
    record_blocked "Configure STOCK_BOT_MODEL_ARTIFACT (existing validated file), STOCK_BOT_DATA_VERSION and STOCK_BOT_FEATURE_VERSION to enable review; no model was fabricated." "nse-manual-review"
  fi
else
  record_blocked "NSE review requires authenticated Upstox quotes; provider credentials are absent." "nse-manual-review"
fi

FINAL="PASS"
if [[ $FAILURES -gt 0 ]]; then FINAL="FAIL"
elif [[ $WARNINGS -gt 0 || $BLOCKED -gt 0 ]]; then FINAL="WARN"; fi

"$PYTHON" - "$STATUS" "$FINAL" "$FAILURES" "$WARNINGS" "$BLOCKED" <<'PY'
import json, sys
from pathlib import Path
path, status, failures, warnings, blocked = sys.argv[1:]
p = Path(path)
data = json.loads(p.read_text(encoding="utf-8"))
data.update({"status": status, "failures": int(failures), "warnings": int(warnings),
             "blocked_stages": int(blocked), "live_broker_execution": "LOCKED"})
p.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
json.loads(p.read_text(encoding="utf-8"))
PY
if [[ $? -ne 0 ]]; then echo "FAIL: could not write/validate status JSON"; exit 70; fi

echo
echo "============================================================"
echo "FINAL STATUS: $FINAL"
echo "FAILURES: $FAILURES | WARNINGS: $WARNINGS | BLOCKED: $BLOCKED"
echo "STATUS FILE: $STATUS"
echo "LOG FILE: $LOG"
echo "LIVE BROKER EXECUTION: LOCKED"
echo "============================================================"
[[ $FAILURES -eq 0 ]]
\\r'/}"
    [[ "$key" =~ ^[A-Za-z_][A-Za-z0-9_]*$ ]] || continue
    case "$key" in
      UPSTOX_ACCESS_TOKEN|UPSTOX_API_KEY|STOCK_BOT_MODEL_ARTIFACT|STOCK_BOT_MODEL_SHA256|STOCK_BOT_MODEL_VERSION|STOCK_BOT_DATA_VERSION|STOCK_BOT_FEATURE_VERSION|STOCK_BOT_OPERATOR_SNAPSHOT|STOCK_BOT_PORTFOLIO_SNAPSHOT|STOCK_BOT_SCAN_TOP) ;;
      *) continue ;;
    esac
    [[ -n "${!key:-}" ]] && continue
    value="${value%="$STATUS" STOCK_BOT_RUN_TIMESTAMP="$STAMP" STOCK_BOT_RUN_MODE="$MODE"
"$PYTHON" - <<'PY'
import json, os
from pathlib import Path
p = Path(os.environ["STOCK_BOT_RUN_STATUS"])
p.write_text(json.dumps({
    "timestamp_utc": os.environ["STOCK_BOT_RUN_TIMESTAMP"],
    "mode": os.environ["STOCK_BOT_RUN_MODE"],
    "status": "RUNNING",
    "live_broker_execution": "LOCKED",
    "stages": []
}, indent=2) + "\n", encoding="utf-8")
PY

record_stage() {
  "$PYTHON" - "$STATUS" "$1" "$2" "$3" <<'PY'
import json, sys
from pathlib import Path
path, name, status, detail = sys.argv[1:]
data = json.loads(Path(path).read_text(encoding="utf-8"))
data["stages"].append({"name": name, "status": status, "detail": detail})
Path(path).write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
PY
}

FAILURES=0
WARNINGS=0
BLOCKED=0
run_required() {
  local name="$1"; shift
  echo; echo ">>> $name"
  if "$@"; then record_stage "$name" "PASS" "Command completed successfully"
  else local rc=$?; record_stage "$name" "FAIL" "Command exited with code $rc"; FAILURES=$((FAILURES + 1)); fi
}
run_optional() {
  local name="$1"; shift
  echo; echo ">>> $name"
  if "$@"; then record_stage "$name" "PASS" "Command completed successfully"
  else local rc=$?; record_stage "$name" "WARN" "Command exited with code $rc"; WARNINGS=$((WARNINGS + 1)); fi
}
record_blocked() {
  echo "BLOCKED: $1"
  record_stage "$2" "BLOCKED" "$1"
  BLOCKED=$((BLOCKED + 1))
}

echo "STOCK_BOT AUTOMATION | UTC=$STAMP | MODE=$MODE | LIVE_BROKER=LOCKED"
PY_VERSION="$("$PYTHON" --version 2>&1)"
echo "Python: $PY_VERSION"
record_stage "python-environment" "PASS" "$PY_VERSION"

if [[ "$MODE" != "--skip-tests" ]]; then
  run_required "unit-regression" "$PYTHON" -m pytest -m "not integration"
  echo; echo ">>> integration-tests"
  "$PYTHON" -m pytest -m integration
  TEST_RC=$?
  if [[ $TEST_RC -eq 0 ]]; then record_stage "integration-tests" "PASS" "Integration tests completed"
  elif [[ $TEST_RC -eq 5 ]]; then record_stage "integration-tests" "WARN" "No integration tests were collected"; WARNINGS=$((WARNINGS + 1))
  else record_stage "integration-tests" "WARN" "Integration tests unavailable or failed (exit $TEST_RC)"; WARNINGS=$((WARNINGS + 1)); fi
else
  record_stage "unit-regression" "SKIPPED" "Explicit --skip-tests requested"
  record_stage "integration-tests" "SKIPPED" "Explicit --skip-tests requested"
fi

echo; echo ">>> readiness-check"
"$PYTHON" main.py --mode readiness
READY_RC=$?
if [[ $READY_RC -eq 0 ]]; then record_stage "readiness-check" "PASS" "All readiness gates passed"
else record_stage "readiness-check" "BLOCKED" "Fail-closed readiness gate returned exit $READY_RC; live trading remains locked"; BLOCKED=$((BLOCKED + 1)); fi

# Presence-only check: never print or persist credential values.
HAS_UPSTOX=0
if [[ -n "${UPSTOX_ACCESS_TOKEN:-}" || -n "${UPSTOX_API_KEY:-}" ]]; then HAS_UPSTOX=1; fi
if [[ $HAS_UPSTOX -eq 1 ]]; then
  run_optional "nse-observation-scan" "$PYTHON" main.py --mode nse-scan --scan-top "${STOCK_BOT_SCAN_TOP:-20}"
else
  record_blocked "Neither UPSTOX_ACCESS_TOKEN nor UPSTOX_API_KEY is set; authenticated quote scan was not attempted." "nse-observation-scan"
fi

# Review requires an existing model plus explicit data/feature contracts.
# This runner never trains, guesses, or fabricates a model artifact.
MODEL_ARTIFACT="${STOCK_BOT_MODEL_ARTIFACT:-}"
DATA_VERSION="${STOCK_BOT_DATA_VERSION:-}"
FEATURE_VERSION="${STOCK_BOT_FEATURE_VERSION:-}"
MODEL_VERSION="${STOCK_BOT_MODEL_VERSION:-phase9-logistic-v1}"
if [[ $HAS_UPSTOX -eq 1 ]]; then
  if [[ -n "$MODEL_ARTIFACT" && -f "$MODEL_ARTIFACT" && -n "$DATA_VERSION" && -n "$FEATURE_VERSION" ]]; then
    MODEL_SHA256="${STOCK_BOT_MODEL_SHA256:-}"
    if [[ -z "$MODEL_SHA256" ]]; then MODEL_SHA256="$(sha256sum "$MODEL_ARTIFACT" | awk '{print $1}')"; fi
    REVIEW_ARGS=(--mode nse-review --scan-top "${STOCK_BOT_SCAN_TOP:-20}" --model-artifact "$MODEL_ARTIFACT" --model-sha256 "$MODEL_SHA256" --model-version "$MODEL_VERSION" --data-version "$DATA_VERSION" --feature-version "$FEATURE_VERSION")
    if [[ -n "${STOCK_BOT_OPERATOR_SNAPSHOT:-}" ]]; then REVIEW_ARGS+=(--operator-snapshot "$STOCK_BOT_OPERATOR_SNAPSHOT"); fi
    if [[ -n "${STOCK_BOT_PORTFOLIO_SNAPSHOT:-}" ]]; then REVIEW_ARGS+=(--portfolio-snapshot "$STOCK_BOT_PORTFOLIO_SNAPSHOT"); fi
    run_optional "nse-manual-review" "$PYTHON" main.py "${REVIEW_ARGS[@]}"
  else
    record_blocked "Configure STOCK_BOT_MODEL_ARTIFACT (existing validated file), STOCK_BOT_DATA_VERSION and STOCK_BOT_FEATURE_VERSION to enable review; no model was fabricated." "nse-manual-review"
  fi
else
  record_blocked "NSE review requires authenticated Upstox quotes; provider credentials are absent." "nse-manual-review"
fi

FINAL="PASS"
if [[ $FAILURES -gt 0 ]]; then FINAL="FAIL"
elif [[ $WARNINGS -gt 0 || $BLOCKED -gt 0 ]]; then FINAL="WARN"; fi

"$PYTHON" - "$STATUS" "$FINAL" "$FAILURES" "$WARNINGS" "$BLOCKED" <<'PY'
import json, sys
from pathlib import Path
path, status, failures, warnings, blocked = sys.argv[1:]
p = Path(path)
data = json.loads(p.read_text(encoding="utf-8"))
data.update({"status": status, "failures": int(failures), "warnings": int(warnings),
             "blocked_stages": int(blocked), "live_broker_execution": "LOCKED"})
p.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
json.loads(p.read_text(encoding="utf-8"))
PY
if [[ $? -ne 0 ]]; then echo "FAIL: could not write/validate status JSON"; exit 70; fi

echo
echo "============================================================"
echo "FINAL STATUS: $FINAL"
echo "FAILURES: $FAILURES | WARNINGS: $WARNINGS | BLOCKED: $BLOCKED"
echo "STATUS FILE: $STATUS"
echo "LOG FILE: $LOG"
echo "LIVE BROKER EXECUTION: LOCKED"
echo "============================================================"
[[ $FAILURES -eq 0 ]]
\\r'}"
    value="${value#\"}"; value="${value%\"}"
    value="${value#\\'}"; value="${value%\\'}"
    [[ "$value" == \\#* ]] && continue
    export "$key=$value"
  done < "$env_file"
}
load_local_env "$ROOT/.env"
load_local_env "$ROOT/deploy_local/.env"

export STOCK_BOT_RUN_STATUS="$STATUS" STOCK_BOT_RUN_TIMESTAMP="$STAMP" STOCK_BOT_RUN_MODE="$MODE"
"$PYTHON" - <<'PY'
import json, os
from pathlib import Path
p = Path(os.environ["STOCK_BOT_RUN_STATUS"])
p.write_text(json.dumps({
    "timestamp_utc": os.environ["STOCK_BOT_RUN_TIMESTAMP"],
    "mode": os.environ["STOCK_BOT_RUN_MODE"],
    "status": "RUNNING",
    "live_broker_execution": "LOCKED",
    "stages": []
}, indent=2) + "\n", encoding="utf-8")
PY

record_stage() {
  "$PYTHON" - "$STATUS" "$1" "$2" "$3" <<'PY'
import json, sys
from pathlib import Path
path, name, status, detail = sys.argv[1:]
data = json.loads(Path(path).read_text(encoding="utf-8"))
data["stages"].append({"name": name, "status": status, "detail": detail})
Path(path).write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
PY
}

FAILURES=0
WARNINGS=0
BLOCKED=0
run_required() {
  local name="$1"; shift
  echo; echo ">>> $name"
  if "$@"; then record_stage "$name" "PASS" "Command completed successfully"
  else local rc=$?; record_stage "$name" "FAIL" "Command exited with code $rc"; FAILURES=$((FAILURES + 1)); fi
}
run_optional() {
  local name="$1"; shift
  echo; echo ">>> $name"
  if "$@"; then record_stage "$name" "PASS" "Command completed successfully"
  else local rc=$?; record_stage "$name" "WARN" "Command exited with code $rc"; WARNINGS=$((WARNINGS + 1)); fi
}
record_blocked() {
  echo "BLOCKED: $1"
  record_stage "$2" "BLOCKED" "$1"
  BLOCKED=$((BLOCKED + 1))
}

echo "STOCK_BOT AUTOMATION | UTC=$STAMP | MODE=$MODE | LIVE_BROKER=LOCKED"
PY_VERSION="$("$PYTHON" --version 2>&1)"
echo "Python: $PY_VERSION"
record_stage "python-environment" "PASS" "$PY_VERSION"

if [[ "$MODE" != "--skip-tests" ]]; then
  run_required "unit-regression" "$PYTHON" -m pytest -m "not integration"
  echo; echo ">>> integration-tests"
  "$PYTHON" -m pytest -m integration
  TEST_RC=$?
  if [[ $TEST_RC -eq 0 ]]; then record_stage "integration-tests" "PASS" "Integration tests completed"
  elif [[ $TEST_RC -eq 5 ]]; then record_stage "integration-tests" "WARN" "No integration tests were collected"; WARNINGS=$((WARNINGS + 1))
  else record_stage "integration-tests" "WARN" "Integration tests unavailable or failed (exit $TEST_RC)"; WARNINGS=$((WARNINGS + 1)); fi
else
  record_stage "unit-regression" "SKIPPED" "Explicit --skip-tests requested"
  record_stage "integration-tests" "SKIPPED" "Explicit --skip-tests requested"
fi

echo; echo ">>> readiness-check"
"$PYTHON" main.py --mode readiness
READY_RC=$?
if [[ $READY_RC -eq 0 ]]; then record_stage "readiness-check" "PASS" "All readiness gates passed"
else record_stage "readiness-check" "BLOCKED" "Fail-closed readiness gate returned exit $READY_RC; live trading remains locked"; BLOCKED=$((BLOCKED + 1)); fi

# Presence-only check: never print or persist credential values.
HAS_UPSTOX=0
if [[ -n "${UPSTOX_ACCESS_TOKEN:-}" || -n "${UPSTOX_API_KEY:-}" ]]; then HAS_UPSTOX=1; fi
if [[ $HAS_UPSTOX -eq 1 ]]; then
  run_optional "nse-observation-scan" "$PYTHON" main.py --mode nse-scan --scan-top "${STOCK_BOT_SCAN_TOP:-20}"
else
  record_blocked "Neither UPSTOX_ACCESS_TOKEN nor UPSTOX_API_KEY is set; authenticated quote scan was not attempted." "nse-observation-scan"
fi

# Review requires an existing model plus explicit data/feature contracts.
# This runner never trains, guesses, or fabricates a model artifact.
MODEL_ARTIFACT="${STOCK_BOT_MODEL_ARTIFACT:-}"
DATA_VERSION="${STOCK_BOT_DATA_VERSION:-}"
FEATURE_VERSION="${STOCK_BOT_FEATURE_VERSION:-}"
MODEL_VERSION="${STOCK_BOT_MODEL_VERSION:-phase9-logistic-v1}"
if [[ $HAS_UPSTOX -eq 1 ]]; then
  if [[ -n "$MODEL_ARTIFACT" && -f "$MODEL_ARTIFACT" && -n "$DATA_VERSION" && -n "$FEATURE_VERSION" ]]; then
    MODEL_SHA256="${STOCK_BOT_MODEL_SHA256:-}"
    if [[ -z "$MODEL_SHA256" ]]; then MODEL_SHA256="$(sha256sum "$MODEL_ARTIFACT" | awk '{print $1}')"; fi
    REVIEW_ARGS=(--mode nse-review --scan-top "${STOCK_BOT_SCAN_TOP:-20}" --model-artifact "$MODEL_ARTIFACT" --model-sha256 "$MODEL_SHA256" --model-version "$MODEL_VERSION" --data-version "$DATA_VERSION" --feature-version "$FEATURE_VERSION")
    if [[ -n "${STOCK_BOT_OPERATOR_SNAPSHOT:-}" ]]; then REVIEW_ARGS+=(--operator-snapshot "$STOCK_BOT_OPERATOR_SNAPSHOT"); fi
    if [[ -n "${STOCK_BOT_PORTFOLIO_SNAPSHOT:-}" ]]; then REVIEW_ARGS+=(--portfolio-snapshot "$STOCK_BOT_PORTFOLIO_SNAPSHOT"); fi
    run_optional "nse-manual-review" "$PYTHON" main.py "${REVIEW_ARGS[@]}"
  else
    record_blocked "Configure STOCK_BOT_MODEL_ARTIFACT (existing validated file), STOCK_BOT_DATA_VERSION and STOCK_BOT_FEATURE_VERSION to enable review; no model was fabricated." "nse-manual-review"
  fi
else
  record_blocked "NSE review requires authenticated Upstox quotes; provider credentials are absent." "nse-manual-review"
fi

FINAL="PASS"
if [[ $FAILURES -gt 0 ]]; then FINAL="FAIL"
elif [[ $WARNINGS -gt 0 || $BLOCKED -gt 0 ]]; then FINAL="WARN"; fi

"$PYTHON" - "$STATUS" "$FINAL" "$FAILURES" "$WARNINGS" "$BLOCKED" <<'PY'
import json, sys
from pathlib import Path
path, status, failures, warnings, blocked = sys.argv[1:]
p = Path(path)
data = json.loads(p.read_text(encoding="utf-8"))
data.update({"status": status, "failures": int(failures), "warnings": int(warnings),
             "blocked_stages": int(blocked), "live_broker_execution": "LOCKED"})
p.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
json.loads(p.read_text(encoding="utf-8"))
PY
if [[ $? -ne 0 ]]; then echo "FAIL: could not write/validate status JSON"; exit 70; fi

echo
echo "============================================================"
echo "FINAL STATUS: $FINAL"
echo "FAILURES: $FAILURES | WARNINGS: $WARNINGS | BLOCKED: $BLOCKED"
echo "STATUS FILE: $STATUS"
echo "LOG FILE: $LOG"
echo "LIVE BROKER EXECUTION: LOCKED"
echo "============================================================"
[[ $FAILURES -eq 0 ]]
