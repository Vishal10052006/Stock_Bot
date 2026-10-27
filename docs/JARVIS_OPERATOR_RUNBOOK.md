# STOCK_BOT JARVIS — OPERATOR RUNBOOK
## Operations, Diagnostics, Disaster Recovery, and Safety Governance

**Document Version:** 1.0.0  
**Phase:** 07 — Production Qualification & Hardening  
**Target Architecture:** Desktop Assistant Shell, Multimodal Voice, Autonomous Intelligence Core, and Real-Market Observation  
**Operating Mode:** STRICT OBSERVATION ONLY  
**Live Execution Status:** FAIL-CLOSED / BROKER LOCKED (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)  
**Holdout Status:** Partition 4 Pristine Sealed  

---

## 1. Environment Prerequisites and Dependencies

### 1.1 Operating System & Platform
- **Supported Platform:** Linux (Ubuntu 22.04 / 24.04 LTS x86_64).
- **Python Runtime:** Python 3.10+ (tested through 3.14 on Linux).
- **Virtual Environment:** Recommended `.venv` under project root (`~/STOCK_MODEL/Stock_Bot/.venv`).
- **Required System Binaries:**
  - Standard Unix utilities: `bash`, `ps`, `pkill`, `find`, `netstat` / `ss`.
  - Audio Hardware Utilities (ALSA): `arecord`, `aplay`.
  - Process & System Telemetry: `psutil`, `nvidia-smi` (optional, for GPU hardware metrics).

### 1.2 Python Dependencies
All dependencies are isolated within `.venv`. Ensure requirements are satisfied prior to launching services:
```bash
source .venv/bin/activate
pip install -r requirements.txt  # If updating dependencies
```

---

## 2. Safe Startup Procedure & Service Ports

JARVIS operates via loopback-only network ports to prevent remote network exposure.

### 2.1 Default Service Port Allocations
| Port | Subsystem / Service | Process Entry Point | Operational Role |
| :---: | :--- | :--- | :--- |
| **8766** | **Unified JARVIS Desktop Server** | `desktop/server.py` | Primary operator interface (17 panels, chat, health, tasks, memory, replay, voice) |
| **8765** | **Legacy Human Review Server** | `dashboard/server.py` | Standalone V1 human-review fallback server |
| **None** | **Live Review Snapshot Publisher** | `scripts/publish_live_review_snapshot.py` | Headless worker writing `.stock_bot_runtime/sessions/LOCAL-REVIEW/operator_snapshot.json` |

### 2.2 Standard Startup Sequence
To start the unified operator desktop in safe observation mode:
```bash
# Step 1: Navigate to repository root
cd /home/vishal-rajbans/STOCK_MODEL/Stock_Bot

# Step 2: Confirm broker execution lock is active
export STOCK_BOT_LIVE_BROKER_ENABLED=false
export STOCK_BOT_APP_ENV=production

# Step 3: Launch Desktop Server (Port 8766)
./.venv/bin/python desktop/server.py --host 127.0.0.1 --port 8766
```

### 2.3 Starting the Live Market Snapshot Worker (Optional)
If live market candle feeds are active:
```bash
./.venv/bin/python scripts/publish_live_review_snapshot.py \
  --output-path .stock_bot_runtime/sessions/LOCAL-REVIEW/operator_snapshot.json \
  --interval 5.0
```

---

## 3. Configuration & Environment Variable Verification

Before operational engagement, verify the runtime environment flags:

```bash
# Verify live broker lock (MUST print 'false' or be unset)
echo "STOCK_BOT_LIVE_BROKER_ENABLED: ${STOCK_BOT_LIVE_BROKER_ENABLED:-false}"

# Verify Python path and virtual environment
which python
python -c "import desktop.server; print('Imports verified successfully')"
```

### Critical Environment Variables
| Variable | Required Setting | Enforced Behavior |
| :--- | :---: | :--- |
| `STOCK_BOT_LIVE_BROKER_ENABLED` | `false` | When `false`, order submission paths raise `LiveBrokerDisabledError` |
| `STOCK_BOT_RUNTIME_DIR` | `.stock_bot_runtime` | Root directory for databases, session logs, and cache |
| `JARVIS_AUTONOMY_LEVEL` | `READ_ONLY` or `ASSISTED` | Restricts automated tool execution to approved least-privilege actions |

---

## 4. Health Checks & Expected Observation-Only Status

### 4.1 CLI Health Check
Execute a loopback HTTP GET request against the health endpoint:
```bash
curl -s http://127.0.0.1:8766/api/health | jq .
```

### 4.2 Expected Health Payload Signature
```json
{
  "status": "HEALTHY",
  "authority": "OBSERVATION_ONLY",
  "live_broker_locked": true,
  "snapshot_available": true,
  "snapshot_freshness": "LIVE",
  "services": [
    {"name": "desktop_server", "status": "UP", "healthy": true},
    {"name": "task_daemon", "status": "RUNNING", "healthy": true},
    {"name": "task_journal", "status": "UP", "healthy": true},
    {"name": "memory_store", "status": "UP", "healthy": true},
    {"name": "stt_service", "status": "READY", "healthy": true},
    {"name": "tts_service", "status": "READY", "healthy": true}
  ]
}
```

If `live_broker_locked` is `false`, **immediately terminate the process**.

---

## 5. Desktop, Timeline, Replay, and Voice Troubleshooting

### 5.1 Browser Interface Access
Navigate to:
```
http://127.0.0.1:8766/
```
Verify the top-right banner displays: `LIVE BROKER: LOCKED`.

### 5.2 Timeline & Session Replay Troubleshooting
- **Symptom:** Timeline shows `No chronological decision events recorded`.
- **Cause:** No `cycles.jsonl` or `manual_review_journal.jsonl` files exist in `.stock_bot_runtime/sessions/<session_id>/`.
- **Remediation:** Check active session ID in Replay dropdown. If testing, select a historical session (e.g. `H04-20261021` or `LOCAL-REVIEW`).

### 5.3 Voice & Audio Hardware Troubleshooting
- **Symptom:** Browser shows `Microphone capture is not supported or permitted`.
- **Cause:** Browser permissions blocked, or accessing via insecure HTTP from remote IP. (Browser `getUserMedia` requires localhost or HTTPS).
- **Remediation:**
  1. Access interface strictly via `http://127.0.0.1:8766/` (not a LAN IP).
  2. Verify ALSA hardware status via backend:
     ```bash
     curl -s http://127.0.0.1:8766/api/voice/devices | jq .
     ```
  3. Inspect audio devices: `arecord -l` and `aplay -l`.

---

## 6. Runtime Database and Log Locations

All runtime state is stored deterministically under `.stock_bot_runtime/`:

```
.stock_bot_runtime/
├── tasks.db                      # SQLite WAL database for background tasks & scheduler
├── memory.db                     # SQLite WAL database for conversational & semantic memory
├── audit.jsonl                   # Cryptographically hash-chained append-only audit trail
├── sessions/                     # Per-session execution logs
│   ├── LOCAL-REVIEW/
│   │   ├── operator_snapshot.json  # Latest real-market snapshot feed
│   │   ├── cycles.jsonl            # Chronological trading cycles
│   │   └── manual_review_journal.jsonl # Human review audit journal
└── logs/                         # Application stdout/stderr logs
```

---

## 7. Backup and Recovery Guidance (Preserving Evidence)

### 7.1 Non-Destructive Backup Procedure
To create an atomic, read-only backup of active runtime state without interrupting services:

```bash
BACKUP_DIR="/tmp/stock_bot_backup_$(date +%Y%m%d_%H%M%S)"
mkdir -p "$BACKUP_DIR"

# 1. Safely backup SQLite databases using sqlite3 online backup API
sqlite3 .stock_bot_runtime/tasks.db ".backup '${BACKUP_DIR}/tasks.db'"
sqlite3 .stock_bot_runtime/memory.db ".backup '${BACKUP_DIR}/memory.db'"

# 2. Copy immutable audit and session journals
cp .stock_bot_runtime/audit.jsonl "$BACKUP_DIR/"
cp -r .stock_bot_runtime/sessions "$BACKUP_DIR/"

echo "Backup complete: ${BACKUP_DIR}"
```

**CAUTION:** Never run `rm -rf .stock_bot_runtime/` or delete `cycles.jsonl` files while the desktop application or replay controller is active.

---

## 8. Safe Shutdown & Task Daemon Behavior

### 8.1 Graceful Shutdown
The desktop server and background task daemon handle `SIGINT` (Ctrl+C) and `SIGTERM` cleanly:
1. Active claimed tasks in-flight are given up to 5.0 seconds to complete cleanly.
2. The SQLite write-ahead log (WAL) checkpoints dirty pages to disk.
3. Audio capture processes (`arecord`) and playback threads (`aplay`) are terminated.
4. Server sockets are unbound.

```bash
# Find and terminate process cleanly
kill -SIGTERM $(pgrep -f "desktop/server.py")
```

---

## 9. Common Failure Symptoms & Diagnostic Commands

| Symptom | Diagnostic Command | Root Cause & Resolution |
| :--- | :--- | :--- |
| **Port Conflict** (`Address already in use: 8766`) | `ss -tulnp \| grep 8766` | An existing desktop server instance is still running. Stop the old instance before restarting. |
| **Database Locked** (`sqlite3.OperationalError: database is locked`) | `fuser .stock_bot_runtime/tasks.db` | Multiple un-synchronized processes accessing DB without WAL. Confirm PRAGMA `journal_mode=WAL` is active. |
| **Snapshot Stale** (`FRESHNESS: STALE`) | `stat .stock_bot_runtime/sessions/LOCAL-REVIEW/operator_snapshot.json` | Snapshot publisher process is stopped or candle interval > 60s. Restart snapshot publisher. |
| **Empty Audio Error** (`No speech detected`) | `arecord -d 2 /tmp/test.wav && aplay /tmp/test.wav` | Microphone hardware volume muted or input gain too low in `alsamixer`. |

---

## 10. Secret Handling and Audio Privacy

1. **Zero Cloud Transmission:**
   - Speech-to-Text inference runs strictly locally via Faster-Whisper CPU weights.
   - Speech synthesis runs strictly locally via Piper or local mock engines.
   - Audio is never transmitted to Google, OpenAI, or external clouds.
2. **Acoustic Secret Sanitization:**
   - Any credentials in text responses (e.g. `Bearer <token>`, `api_key: <key>`, `password is <pwd>`) are scrubbed by `scrub_secrets_from_speech` before audio synthesis.
3. **Log Masking:**
   - Authorization headers and tokens are masked as `[REDACTED_SECRET]` in `audit.jsonl`.

---

## 11. Explicit Limitations and Known Issues

1. **Simulated Paper Execution Only:**
   - JARVIS has zero broker integration credentials configured. Live order routing to Zerodha/Upstox/NSE is disabled by architectural policy.
2. **5-Minute Bar Granularity:**
   - Replay and scanner operate on 5-minute OHLCV candles. High-frequency tick data (L2/L3 order book) is not captured.
3. **Partition 4 Holdout Sealing:**
   - Research experiments and parameter tuning are strictly forbidden on Partition 4 (Sept 16 – Oct 24, 2026). Access triggers `HoldoutViolationError`.
4. **Browser MediaRecorder Requirement:**
   - Voice input through the browser UI requires standard HTML5 WebAudio support (Chrome/Chromium recommended).

---

## 12. Emergency Stop & Escalation Procedures

If abnormal behavior, anomalous loopback requests, or un-gated executions are suspected:

### Emergency Killswitch
```bash
# Immediate emergency shutdown of all Stock_Bot processes
pkill -9 -f "desktop/server.py"
pkill -9 -f "dashboard/server.py"
pkill -9 -f "publish_live_review_snapshot.py"
pkill -9 -f "arecord"
pkill -9 -f "aplay"

# Set environment variable killswitch
export STOCK_BOT_LIVE_BROKER_ENABLED=false
```

---

## 13. Distinction Between Paper/Observation and Live Execution

| Property | Paper / Observation Mode (Active) | Live Execution Mode (LOCKED) |
| :--- | :--- | :--- |
| **Execution Authority** | `OBSERVATION_ONLY` | Multi-role dual approval required |
| **Orders Dispatched** | Simulated in memory (`paper/sessions/`) | External exchange broker order |
| **Risk Constraints** | `RiskConfig(allow_resize=False)` | Production risk gateway |
| **Replay Behavior** | `live_mutation=False` | N/A (Replay never trades live) |
| **Operator Review** | Educational / Logging decision | Broker authorization |

**Conclusion:** JARVIS is certified as an **Observation, Research, and Human-Review Workspace**. It is NOT authorized for unattended live trade routing.

---

## 14. Production Maintenance and Continuous Verification Operational Procedure

### 14.1 Continuous Verification Workflow Overview
To sustain operational reliability, maintain audit-readiness, and prevent drift without creating speculative roadmap phases, operators must follow this continuous verification protocol:

```
[Preflight Safety Check] -> [Release Gate Pipeline] -> [Subsystem Health Audits] -> [Observational Telemetry]
```

### 14.2 Non-Destructive Maintenance Audit Commands

1. **Safety Preflight & Release Gate Pipeline (Automated Module G05):**
   ```bash
   ./.venv/bin/python scripts/run_release_gate.py
   ```
   *Pass Criteria:* All 7 gates pass (Safety preflight, 836 static syntax files, security contracts, persistent tasks, strategy lab, full pipeline, and roadmap E2E). Emits `docs/RELEASE_GATE_VERIFICATION_REPORT.json`.

2. **Live Review Environment Boundary Verification:**
   ```bash
   ./.venv/bin/python scripts/validate_live_review_env.py
   ```
   *Pass Criteria:* Reports `[LIVE-REVIEW PREFLIGHT] CONFIGURATION OK`, `Network calls: False`, `Broker orders: False`, `Execution authority: HUMAN_MANUAL_BUY_SELL`.

3. **Live Market Feed Observation (NSE Trading Session):**
   ```bash
   ./.venv/bin/python scripts/smoke_test_upstox_feed.py
   ./.venv/bin/python scripts/run_phase08_5_stage_b_observation.py
   ```
   *Pass Criteria:* Connects to Upstox V3 WebSocket without credential leakage, receives genuine trade/LTPC ticks, 0 clock skew, circuit breaker `CLOSED`, and saves evidence to `paper/sessions/STAGE_B_LIVE_OBSERVATION/`.

4. **Candidate Improvement & Governance Audit:**
   ```bash
   ./.venv/bin/pytest tests/candidate_improvement/ -q
   ```
   *Pass Criteria:* All 242 tests pass; Partition 4 holdout verified `SEALED_PRISTINE`.

5. **Subsystem Regression Sweeps:**
   ```bash
   ./.venv/bin/pytest tests/trading/ tests/desktop/ -q
   ./.venv/bin/pytest tests/research/ tests/backtesting/ -q
   ./.venv/bin/pytest tests/jarvis/ -q
   ```
   *Pass Criteria:* 100% pass rate across trading (294), research/backtesting (334), and Jarvis core (329).

### 14.3 Maintenance Audit Results (Verified 2026-10-26)
- **Total Tests Executed:** 1,470 tests executed; 1,470 passed (0 failed, 0 skipped).
- **Static Compilation:** 836 Python source files validated without syntax errors.
- **Release Gate Duration:** 21.41s (Manifest SHA-256: `3f12cfb89162e6326236907bf441be60f752f27ecbc0f36e31523b480f4bd4c9`).
- **Live Safety Invariant:** `LIVE_LOCKED` verified enforced; `STOCK_BOT_LIVE_BROKER_ENABLED=false`.
- **Risk Invariant:** `RiskConfig(allow_resize=False)` verified frozen.
- **Holdout Invariant:** Partition 4 (`2026-09-16` to `2026-10-24`) verified `SEALED_PRISTINE` via `HoldoutGuard`.

### 14.4 Remaining Operational Risks & Manual Run Procedures
1. **Upstox Daily Token Expiry:** Upstox OAuth2 tokens expire daily at 03:30 AM IST. Operator must obtain a fresh access token before the morning NSE market opening and update `.env` via `STOCK_BOT_ENV_FILE` or environment variables without committing secrets to Git.
2. **Desktop UI Observation Confinement:** The desktop server (`desktop/server.py`) operates strictly under `OBSERVATION_ONLY` authority. Any browser turn attempting `buy`, `sell`, or broker order placement is rejected fail-closed at the `IntentParser` and `PermissionManager` boundaries.
3. **Repository Tree Stewardship:** Working tree changes (e.g. uncommitted features in `jarvis/`, `desktop/`, and governance records) must never be cleaned or reset using destructive Git operations (`git reset --hard` or `git clean -fd`). All operational maintenance must run non-destructively.


