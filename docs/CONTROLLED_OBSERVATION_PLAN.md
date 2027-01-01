# STOCK_BOT — Controlled Observation & Operational Validation Plan

## 1. Operational Scope & Guiding Principles

This document specifies the operational procedure, timing, monitoring metrics, failure thresholds, reconciliation routines, and safety boundaries for the **Controlled Observation & Operational Validation Phase** of STOCK_BOT.

### Mandatory Safety Invariants (Non-Negotiable)
Throughout all observation operations, the following safety gates remain locked and inviolable:
1. **Live Broker Lock:** `STOCK_BOT_LIVE_BROKER_ENABLED=false` strictly enforced in process environment and hardcoded fallback. Zero real-money broker orders permitted.
2. **Frozen Position Sizing:** `RiskConfig(allow_resize=False)` strictly enforced. No dynamic risk expansion permitted.
3. **Partition 4 Sealed:** Holdout dataset `P4_FINAL_OUT_OF_SAMPLE_HOLDOUT` (`2026-04-01` to `2026-06-30`) remains `SEALED_PRISTINE` under `HoldoutGuard`. Zero access permitted.
4. **Execution Authority:** Strictly `OBSERVATION_ONLY` / `HUMAN_MANUAL_BUY_SELL`. All UI actions require explicit human operator confirmation.
5. **No Blind Trust:** All runtime logs, feeds, and telemetry must be backed by verifiable hashes and recorded timestamps.

---

## 2. Daily Observation Timetable (Asia/Kolkata IST)

NSE equity cash market trading operates from 09:15:00 to 15:30:00 IST on standard trading days. Observation routines must follow this synchronized timetable:

| Window (IST) | Phase | Operational Objective | Authorized Commands / Actions |
| :--- | :--- | :--- | :--- |
| **03:30 – 04:00** | Token Check | Confirm Upstox API credentials validity. | Verify daily OAuth token freshness via Upstox Auth CLI. |
| **08:45 – 09:05** | Pre-Market Preflight | Execute environmental, calendar, and port validation. | `.venv/bin/python scripts/preflight_session_readiness.py`<br>`.venv/bin/python scripts/validate_live_review_env.py` |
| **09:08 – 09:14** | Stack Startup | Launch snapshot publisher and desktop monitoring UI. | `./start_all.sh 8766 1.0` or background launcher. |
| **09:15 – 15:30** | Active Observation | Continuous feed ingestion, signal inference, and UI review. | Monitor Desktop UI at `http://127.0.0.1:8766`<br>Run bounded sweeps: `scripts/run_phase08_5_stage_b_observation.py` |
| **15:30 – 15:45** | Post-Market Reconciliation | Reconcile 75 five-minute bars per symbol, audit logs, verify zero broker fills. | Execute post-market session audit and manifest generation. |
| **15:45 – 16:00** | Evidence Archival | Commit session summary, telemetry, and SHA-256 manifests. | Save to `paper/sessions/STAGE_B_LIVE_OBSERVATION/` and update status log. |

---

## 3. Architecture & Data Flow

```
+-------------------------------------------------------------------------------+
|                             UPSTOX V3 MARKET FEED                             |
+-------------------------------------------------------------------------------+
                                      │
                                      ▼
+-------------------------------------------------------------------------------+
|                       MarketDataFreshnessValidator                            |
|  - Timezone: Asia/Kolkata (IST)                                              |
|  - Live threshold: <= 300s                                                    |
|  - Delayed threshold: 300s < t <= 900s                                        |
|  - Max future clock skew: <= 2.0s (fail-closed -> UNAVAILABLE)                |
+-------------------------------------------------------------------------------+
                                      │
                                      ▼
+-------------------------------------------------------------------------------+
|                           maahi.hardening.CircuitBreaker                       |
|  - Name: "market_feed"                                                        |
|  - Failure threshold: 3 consecutive errors -> State: OPEN                     |
|  - Recovery timeout: 15.0s -> State: HALF_OPEN probe                          |
|  - Fast-fails all callers while OPEN                                          |
+-------------------------------------------------------------------------------+
                                      │
                                      ▼
+-------------------------------------------------------------------------------+
|                          RuntimeSnapshotBridge                                |
|  - Destination: paper/sessions/operator_snapshot.json                         |
|  - Atomic write: write to .tmp -> rename                                      |
|  - Read models: LiveReviewPanelState, RiskPanelState, SystemHealthState       |
+-------------------------------------------------------------------------------+
                                      │
                                      ▼
+-------------------------------------------------------------------------------+
|                        Desktop Review UI (Port 8766)                          |
|  - Authority: OBSERVATION_ONLY                                                |
|  - Broker locked: True                                                        |
|  - Telemetry & risk panels updated at 1.0s cadence                            |
+-------------------------------------------------------------------------------+
```

---

## 4. Key Monitoring Metrics & Failure Thresholds

| Metric | Target / Nominal | Degraded Warning | Hard Failure / Abort Trigger |
| :--- | :--- | :--- | :--- |
| **Market Data Freshness** | Age $\le 300\text{s}$ (`LIVE`) | $300\text{s} < \text{Age} \le 900\text{s}$ (`DELAYED`) | $\text{Age} > 900\text{s}$ (`STALE`) or Future Skew $> 2.0\text{s}$ |
| **Feed Error Frequency** | 0 errors | 1–2 intermittent errors | 3 consecutive errors trips `CircuitBreaker` to `OPEN` |
| **Snapshot Cadence** | $1.0\text{s} \pm 0.2\text{s}$ | $> 5.0\text{s}$ update delay | Publisher process dies or snapshot stale $> 300\text{s}$ |
| **Model Inference Latency** | $< 50\text{ms}$ per symbol | $50\text{ms} - 200\text{ms}$ | $> 500\text{ms}$ per cycle across universe |
| **Broker Execution Boundary** | `broker_orders = 0` | None tolerated | Any attempt to dispatch live order triggers immediate crash |
| **Host System Resource** | CPU $< 20\%$, RAM $< 1\text{GB}$ | CPU $> 50\%$, RAM $> 2\text{GB}$ | Out of memory or disk space exhaustion |

---

## 5. Session Reconciliation Procedure

At the conclusion of each trading session (15:30 IST):

1. **Bar Count Integrity Audit:**
   - Standard NSE session spans 09:15 to 15:30 (375 minutes).
   - In 5-minute timeframe, exactly **75 completed bars** must exist for each active universe symbol (`ITC`, `RELIANCE`, `HDFCBANK`, `TCS`, `EICHERMOT`).
   - Any gap in timestamps $> 5\text{m}$ must be classified and logged with provider status.
2. **Zero-Order Verification:**
   - Inspect broker activity logs and order books.
   - Confirm `broker_orders_placed == 0` and `fill_count == 0`.
   - Confirm no network calls reached live broker order endpoints.
3. **Signal & Risk Audit:**
   - Audit `paper/sessions/cycles.jsonl` for signal consistency.
   - Reconcile model candidate signals against the frozen H25 baseline rules.
   - Verify that all risk checks recorded `allow_resize=False`.
4. **Cryptographic Integrity Manifest:**
   - Compute SHA-256 hashes of all session artifacts:
     - `paper/sessions/operator_snapshot.json`
     - `paper/sessions/cycles.jsonl`
     - `paper/sessions/STAGE_B_LIVE_OBSERVATION/stage_b_live_observation_evidence.json`
     - `paper/sessions/STAGE_B_LIVE_OBSERVATION/stage_b_live_feed_telemetry.json`
     - `paper/sessions/STAGE_B_LIVE_OBSERVATION/stage_b_observation_summary.json`
   - Store checksums in the session reconciliation ledger.

---

## 6. Stop Conditions & Emergency Killswitches

The operator or system must abort observation immediately upon encountering any of the following stop conditions:

1. **Safety Violation:** Any condition where `STOCK_BOT_LIVE_BROKER_ENABLED` evaluates to `true` or risk sizing flags `allow_resize=True`.
2. **Circuit Breaker Trip:** If the market feed circuit breaker trips to `OPEN` and fails to recover within 3 consecutive probe attempts (45 seconds), the observation process must be paused and investigated.
3. **Clock Skew Anomaly:** System clock drifts $> 2.0\text{s}$ relative to exchange NTP timestamps.
4. **Data Corruption:** Unreadable or malformed JSON payloads in `operator_snapshot.json` or corrupted SQLite database journals.
5. **Operator Emergency Stop:** Manual intervention via UI emergency halt button or terminal `SIGINT` (`Ctrl+C`). All background threads must terminate within 2.0 seconds.
