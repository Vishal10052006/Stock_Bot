# STOCK_BOT V1 Production Operating Procedure

- **Version:** V1.11 Production Freeze
- **Execution Authority:** MANUAL_REAL_MONEY_REVIEW
- **Automated Execution:** DISABLED / STRICTLY PROHIBITED
- **Broker Orders:** 0 (`BrokerLockGuard.assert_live_broker_locked()`)

---

## 1. System Scope & Mandatory Safety Invariants

STOCK_BOT V1 is an air-gapped, recommendation-only quantitative trading desk for the National Stock Exchange of India (NSE). It evaluates market opportunities and presents structured evidence for human review.

The complete decision flow is:
$$\text{Whole NSE Scan} \longrightarrow \text{Tradability} \longrightarrow \text{Pre-Filter} \longrightarrow \text{Candidate Ranking} \longrightarrow \text{Portfolio Check} \longrightarrow \text{Research / Analysis} \longrightarrow \text{Prediction Engine} \longrightarrow \text{Strategy Rules} \longrightarrow \text{Risk Controls} \longrightarrow \text{Level Geometry} \longrightarrow \text{Final 11 Hard Gates} \longrightarrow \text{Dashboard} \longrightarrow \text{Human Review} \longrightarrow \text{Manual Execution}$$

### Core Safety Invariants:
1. **Zero Broker Execution**: Automatic order placement, cancellation, or modification is strictly disabled at the binary/library level. `STOCK_BOT_LIVE_BROKER_ENABLED` must be `false`.
2. **Fail-Closed Presentation**: Missing, stale, future-leaked, or contradictory data forces the output to `WAIT`.
3. **No Phantom Levels**: A `WAIT` signal strictly exposes `None` for entry price, stop loss, target, and risk/reward.
4. **Human Authority Only**: The manual review action (`ACCEPT` or `REJECT`) records an audit event in the journal; it does not trigger any electronic order routing.

---

## 2. Safe Operator Startup Procedure

### Prerequisites & Pre-Flight Checks:
1. Ensure Python 3.11+ virtual environment is active: `.venv/bin/activate`.
2. Ensure `STOCK_BOT_LIVE_BROKER_ENABLED=false` is set in the environment.
3. Verify Upstox API credentials (`UPSTOX_ACCESS_TOKEN`, `UPSTOX_API_KEY`) are loaded via environment variables only (never hardcoded).
4. Verify the static egress IPv4 address matches the Upstox developer console whitelist.

### Startup Commands:

#### Step 2.1 — Launch Snapshot Publisher (Daemon or Periodic)
Generates the canonical multi-asset snapshot and evaluates live market quotes against the 11 hard gates:
```bash
# Single evaluation run:
.venv/bin/python scripts/publish_live_review_snapshot.py --output .stock_bot_runtime/operator_snapshot.json

# Continuous 5-minute evaluation loop during live market hours:
.venv/bin/python scripts/publish_live_review_snapshot.py --continuous --output .stock_bot_runtime/operator_snapshot.json
```

#### Step 2.2 — Launch Full Whole-NSE Strategy Pipeline (Scheduled Execution)
```bash
.venv/bin/python main.py \
  --mode nse-review \
  --scan-top 20 \
  --model-artifact artifacts/phase9_model.joblib \
  --model-sha256 <SHA256_HASH> \
  --data-version upstox-live-v1 \
  --feature-version v1.0 \
  --benchmark-symbol NIFTY50 \
  --portfolio-snapshot .stock_bot_runtime/portfolio/portfolio_snapshot.json \
  --operator-snapshot .stock_bot_runtime/operator_snapshot.json
```

#### Step 2.3 — Launch Operator Dashboard Server
Starts the local human-review web interface on `http://127.0.0.1:8000`:
```bash
.venv/bin/python -m dashboard.server \
  --port 8000 \
  --snapshot .stock_bot_runtime/operator_snapshot.json \
  --journal .stock_bot_runtime/manual_review.jsonl
```

---

## 3. Data Freshness & Lifecycle Health Verification

### 3.1 Freshness Verification:
1. Open the dashboard at `http://localhost:8000`.
2. Verify the live status pill in the top header:
   - `● NSE Cash Market: LIVE_MARKET_OBSERVED`
   - `Market Data: LIVE`
   - `Valid until: <HH:MM:SS> IST`
3. If market data freshness degrades beyond 300 seconds (5 minutes) during open hours, the indicator changes to `STALE` and the hard gate `data_fresh` flips to `False`. The desk will immediately fail closed to `WAIT`.

### 3.2 Lifecycle Stage Audit:
The background lifecycle transitions through four scheduled stages:
- **`PRE_OPEN` (09:00 - 09:15 IST)**: Pre-market discovery, system health check, and broker lock assertion. Execution timing is measured in milliseconds (`duration_ms`).
- **`ACTIVE_MARKET` (09:15 - 15:30 IST)**: Live market monitoring, 5-minute candle aggregation, and continuous in-flight persistence with heartbeat tracking.
- **`MARKET_CLOSE` (15:30 - 16:00 IST)**: End-of-session reconciliation, position verification, and daily metrics archival.
- **`NIGHT_RESEARCH` (18:00 - 04:00 IST)**: Offline hypothesis validation, backtesting, and self-learning dataset registry check.

Verify lifecycle state via API or CLI:
```bash
curl -s http://localhost:8000/api/v1/lifecycle | jq .
```

---

## 4. Recommendation & Evidence Inspection

### 4.1 Canonical Contract Fields:
When inspecting a candidate setup on the Primary Candidates Desk:
- **Decision**: `BUY`, `SELL` (or `SHORT`), or `WAIT`.
- **Symbol**: NSE equity symbol (e.g., `ITC`, `HDFCBANK`).
- **Entry Price**: Stated in INR (₹). Positive and finite number.
- **Stop Loss**: Mandatory risk boundary.
  - For `BUY`: must satisfy $\text{Stop Loss} < \text{Entry}$.
  - For `SELL`/`SHORT`: must satisfy $\text{Stop Loss} > \text{Entry}$.
- **Target Price**: Mandatory profit boundary.
  - For `BUY`: must satisfy $\text{Target} > \text{Entry}$.
  - For `SELL`/`SHORT`: must satisfy $\text{Target} < \text{Entry}$.
- **Risk/Reward (R:R)**: Calculated as $\frac{|\text{Target} - \text{Entry}|}{|\text{Entry} - \text{Stop Loss}|}$. Must be $\ge 1.5\text{R}$ (default threshold).
- **Valid-Until**: Bounded to the completed 5-minute candle window. If current time exceeds `valid_until`, the signal is expired and cannot be accepted.

### 4.2 Evidence Subsystems:
Examine the four distinct evidence cards in `#evidenceView`:
1. **News & Research**: Real-time regulatory, macro, and entity-specific news sentiment and contagion risk.
2. **Technical**: Multi-timeframe trend, VWAP slope, EMA ribbons, RSI, and candlestick structure.
3. **Fundamental**: Balance sheet strength, institutional shareholding, and net interest margins.
4. **Market & Sector**: NIFTY 50 benchmark momentum, sector index breadth, and relative volume.

Every evidence item must have an explicit timestamp $\le \text{decision timestamp}$ to guarantee causality (no future leakage).

---

## 5. Interpreting WAIT States & Rejected Gates

If no trade setup is actionable, the dashboard renders an explicit **NO TRADE** banner with the precise failure rationale.

### The 11 Canonical Hard Gates (`V1_HARD_GATE_NAMES`):
All 11 gates must evaluate to `True` for an actionable recommendation:
1. `tradable`: Stock is actively traded, not suspended or under circuit limit.
2. `data_fresh`: Feed latency $\le 300$ seconds during market hours.
3. `causal`: All features, indicators, and evidence strictly precede decision time.
4. `research_valid`: Research provider active, healthy, and not vetoed by SEBI/regulatory blocks.
5. `analysis_valid`: Technical and statistical analysis completed without errors.
6. `prediction_valid`: Calibrated probability model evaluated and class is not `NO_EDGE`.
7. `strategy_approved`: Strategy rules (breakout/VWAP) satisfied; not in 09:15-09:30 opening chop or post-14:45 cutoff.
8. `risk_approved`: Risk controls approve sizing and loss boundaries; news risk clear.
9. `portfolio_approved`: Portfolio capacity check confirms exposure limits.
10. `entry_sl_target_valid`: Trade levels are positive, finite numbers with valid directional orientation.
11. `rr_valid`: Computed R:R matches level geometry and meets minimum payoff ratio.

### Inspecting WAIT Rationale:
- Examine `signal.wait_reasons` displayed in `#v1NoTradeReason`.
- Review `#rejectedCandidates` to see which specific gates disqualified secondary candidates.
- Review `#unavailableEvidence` to identify degraded feeds or offline providers.

---

## 6. Manual Review & Journal Recording

The operator holds sole trading authority. The system operates strictly as decision support.

### 6.1 Recording Review Actions:
1. In the web dashboard, inspect the current setup.
2. To approve: Click **"ACCEPT SETUP"**. Enter a mandatory review note detailing the rationale.
3. To decline: Click **"REJECT SETUP"**. Enter the rejection reason (e.g., market chop, macro risk).
4. Review actions are written immutably to `.stock_bot_runtime/manual_review.jsonl`.

### 6.2 Manual Review API:
```bash
curl -X POST http://localhost:8000/api/v1/review \
  -H "Content-Type: application/json" \
  -d '{
    "action": "ACCEPT",
    "symbol": "ITC",
    "review_note": "VWAP confirmation observed on 5m chart with positive sector momentum."
  }'
```

### 6.3 Independent Fail-Closed Server Validation:
The backend server validates the review request independently before appending to the journal:
- Rejects acceptance if the signal is `WAIT`.
- Rejects acceptance if market data is `STALE`, `MARKET_CLOSED`, or `FEED_ERROR`.
- Rejects acceptance if the signal's `valid_until` has expired.
- Rejects acceptance if hard gates are unapproved.

---

## 7. Handling Degraded, Unavailable, or Contradictory Data

| Condition | Observable Symptom | System Behavior | Operator Action |
|---|---|---|---|
| **Feed Latency / Outage** | `Market Data: STALE` | `data_fresh` gate fails; desk switches to `WAIT`; levels zeroed out. | Check Upstox network connection; do not trade. |
| **Market Closed / Weekend** | `Market Data: MARKET_CLOSED` | Desk displays prior session historical candles; signal is `WAIT`; levels null. | Review past performance; orders blocked. |
| **Missing Evidence** | `⚠️ Explicit Unavailable Evidence` in card | Missing source flagged; if non-critical, noted in audit; if critical, fails closed. | Check provider API status or credentials. |
| **News Risk Block** | `M3 News Risk Gate BLOCKED` | `research_valid` & `risk_approved` set to `False`; candidate invalidated. | Investigate news item in news subview. |
| **Midday Chop / 10 AM Cutoff** | `Decision deadline passed (10:00 AM IST)` | New setups suppressed; monitoring mode only. | Capital preserved; no new manual trades. |

---

## 8. Safe Shutdown & Diagnostic Procedures

### 8.1 Graceful Shutdown:
1. Send `SIGINT` (Ctrl+C) to the dashboard server and background publisher.
2. The orchestrator catches the signal, records clean stage completion in `.stock_bot_runtime/lifecycle_jobs.jsonl`, and exits.
3. Verify no lingering processes exist:
   ```bash
   pgrep -fl "publish_live_review_snapshot|dashboard.server|maahi.lifecycle"
   ```

### 8.2 Failure Diagnostics & Crash Recovery:
If a crash occurs (e.g., power loss, kernel OOM):
1. Inspect the runtime logs:
   ```bash
   cat .stock_bot_runtime/lifecycle_jobs.jsonl | tail -n 20 | jq .
   ```
2. Upon restart, `MaahiLifecycleOrchestrator` automatically inspects previous in-flight jobs. If the owning PID is dead, it classifies the job as `INTERRUPTED` with `Process crashed or was killed: Owning process (PID <PID>) terminated unexpectedly`.
3. Run the automated static alignment diagnostic:
   ```bash
   .venv/bin/python scripts/audit_v1_alignment.py
   ```
4. Run real-market snapshot verification:
   ```bash
   .venv/bin/python scripts/accept_v1_real_market.py .stock_bot_runtime/operator_snapshot.json
   ```

---

## 9. Absolute Prohibition on Live Broker Automation

Under no circumstances should automated execution parameters be enabled in V1:
- `STOCK_BOT_LIVE_BROKER_ENABLED` must remain `false`.
- `BrokerLockGuard.assert_live_broker_locked()` is called at process start and across all trading modules.
- Any attempt to set `broker_execution=True` on `V1SignalContract` raises a fatal `ValueError`.
- Live order placement is deferred to post-V1 roadmap milestones after extended shadow evaluation.
