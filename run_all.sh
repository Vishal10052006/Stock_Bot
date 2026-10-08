#!/usr/bin/env bash
# STOCK_BOT — single-command local automation launcher.
# Usage: ./run_all.sh | ./run_all.sh --one-hour
# No live broker order path is enabled by this launcher.

set -u
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$ROOT"
MODE="${1:-full}"
LOG_DIR="$ROOT/artifacts/auto_run"
mkdir -p "$LOG_DIR"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
LOG="$LOG_DIR/run_${STAMP}.log"
STATUS="$LOG_DIR/status_${STAMP}.json"
LOCK_DIR="$ROOT/.stock_bot_run.lock"
cleanup(){ rm -rf "$LOCK_DIR" 2>/dev/null || true; }
trap cleanup EXIT INT TERM
if ! mkdir "$LOCK_DIR" 2>/dev/null; then echo "BLOCKED: another STOCK_BOT automation run is active."; exit 3; fi
exec > >(tee -a "$LOG") 2>&1
echo "STOCK_BOT AUTOMATION | UTC=$STAMP | MODE=$MODE | LIVE_BROKER=LOCKED"
PYTHON="${PYTHON:-python3}"
if [[ -x "$ROOT/.venv/bin/python" ]]; then PYTHON="$ROOT/.venv/bin/python"; fi
declare -a RESULTS=()
FAILURES=0
WARNINGS=0
run_stage(){ local name="$1"; shift; echo ">>> $name"; if "$@"; then RESULTS+=("{\"stage\":\"$name\",\"status\":\"PASS\"}"); else RESULTS+=("{\"stage\":\"$name\",\"status\":\"FAIL\"}"); FAILURES=$((FAILURES+1)); return 1; fi; }
run_optional(){ local name="$1"; shift; echo ">>> $name"; if "$@"; then RESULTS+=("{\"stage\":\"$name\",\"status\":\"PASS\"}"); else RESULTS+=("{\"stage\":\"$name\",\"status\":\"WARN\"}"); WARNINGS=$((WARNINGS+1)); fi; }
run_stage "python-environment" "$PYTHON" -c 'import sys; print(sys.version)'
run_stage "unit-regression" "$PYTHON" -m pytest -m "not integration"
run_optional "integration-tests" "$PYTHON" -m pytest -m integration
if [[ "$MODE" == "--one-hour" || "$MODE" == "one-hour" ]]; then
  run_optional "readiness-check" "$PYTHON" main.py --mode readiness
  END_EPOCH=$(( $(date +%s) + 3600 ))
  while [[ "$(date +%s)" -lt "$END_EPOCH" ]]; do
    echo ">>> nse-scan cycle $(date -u +%Y-%m-%dT%H:%M:%SZ)"
    run_optional "nse-observation-scan" "$PYTHON" main.py --mode nse-scan --scan-top 20
    run_optional "nse-manual-review" "$PYTHON" main.py --mode nse-review
    REMAIN=$(( END_EPOCH - $(date +%s) ))
    [[ "$REMAIN" -gt 300 ]] && sleep 300 || [[ "$REMAIN" -gt 0 ]] && sleep "$REMAIN"
  done
else
  run_optional "readiness-check" "$PYTHON" main.py --mode readiness
  run_optional "nse-observation-scan" "$PYTHON" main.py --mode nse-scan --scan-top 20
  run_optional "nse-manual-review" "$PYTHON" main.py --mode nse-review
fi
FINAL="PASS"
[[ "$FAILURES" -gt 0 ]] && FINAL="FAIL"
[[ "$FAILURES" -eq 0 && "$WARNINGS" -gt 0 ]] && FINAL="WARN"
python_status="$("$PYTHON" - "$STAMP" "$MODE" "$FINAL" "$FAILURES" "$WARNINGS" "${RESULTS[*]:-}" <<'PY'
import json,sys
stamp,mode,status,failures,warnings,results=sys.argv[1:]
items=[]
for x in results.split("} {"):
    x=x.strip()
    if not x: continue
    if not x.startswith("{"): x="{"+x
    if not x.endswith("}"): x=x+"}"
    try: items.append(json.loads(x))
    except Exception: pass
print(json.dumps({"timestamp_utc":stamp,"mode":mode,"status":status,"failures":int(failures),"warnings":int(warnings),"live_broker_execution":"LOCKED","results":items},indent=2))
PY
)"
printf "%s\n" "$python_status" > "$STATUS"
echo "FINAL STATUS: $FINAL | FAILURES=$FAILURES | WARNINGS=$WARNINGS"
echo "STATUS FILE: $STATUS"
echo "LOG FILE: $LOG"
[[ "$FAILURES" -eq 0 ]]