# STOCK_BOT — PHASE 4.15: ROOT-CAUSE INVESTIGATION REPORT
## FORENSIC TRACE OF OBSERVATION PIPELINE DISCONNECT & ARCHITECTURAL ROOT CAUSES

**Document ID:** `DOC-P415-ROOT-CAUSE-2026-V1`  
**Classification:** Distributed Systems Reliability, Feed Architecture & Forensic Engineering  
**Author:** Principal Distributed Systems Engineer & Market Data Infrastructure Engineer  
**Date:** `2026-11-17`  
**Session Audited:** `SESSION-20261117-STAGE-B`  
**Production Champion:** `v2.5-prod-champion` (Locked & Intact)  
**Execution Authority:** `OBSERVATION_ONLY` (`STOCK_BOT_LIVE_BROKER_ENABLED=false` Strictly Enforced)  

---

### 1. EXECUTIVE SUMMARY

The Phase 4.14 mid-session forensic audit revealed a fundamental architectural disconnect between the operational processes running in the system:
1. The desktop review desk publisher (`scripts/publish_live_review_snapshot.py`) was continuously active (37,500+ cycles) and populating `.stock_bot_runtime/sessions/LOCAL-REVIEW/operator_snapshot.json`.
2. The prospective observation scheduler (`trading/observation/daily_scheduler.py`) had logged only 0.8 seconds of uptime, had received zero WebSocket bars, and had recorded zero ticks.
3. The candles in `operator_snapshot.json` were derived from Upstox REST historical API queries (`/v2/historical-candle/...`), which cannot qualify as genuine prospective WebSocket evidence under governance rules.
4. `BHARTIARTL` (a primary leader for Candidate C6) was absent from `DEFAULT_UNIVERSE`, replaced by `EICHERMOT`.
5. Reported latency statistics ($N = 4,210$) and candidate rejection reasons ("Volatility filter") were unpersisted extrapolations rather than values derived from a persisted tick ledger.

This report traces the entire runtime path from Upstox edge to candidate evaluation and documents the precise breakpoints that caused this disconnect.

---

### 2. COMPLETE RUNTIME PATH TRACE & SYSTEMIC BREAKPOINTS

```
+----------------------------------------------------------------------------------------------------+
|                                    UPSTOX CLOUD / BROKER EDGE                                      |
|  - Auth Endpoint: https://api.upstox.com/v3/feed/market-data-feed/authorize (HTTP 200 OK)           |
|  - Stream URI: wss://wsfeeder-api.upstox.com/market-data-feeder/v3/upstox-developer-api/feeds      |
+----------------------------------------------------------------------------------------------------+
                                                  |
                         =================================================
                         | BREAKPOINT 1: DUAL-PATH RUNTIME DISCONNECT     |
                         =================================================
                                 /                               \
                                /                                 \
  [PATH A: DESKTOP REVIEW DESK]                                   [PATH B: OBSERVATION SCHEDULER]
  `scripts/publish_live_review_snapshot.py`                      `trading/observation/daily_scheduler.py`
  - Polls Upstox REST candle API (`/v2/historical-candle/...`)   - Checks authorization via preflight
  - Generates `operator_snapshot.json` & `cycles.jsonl`           - Writes `daily_observation_telemetry.json` (0.8s)
  - Universe: RELIANCE, ITC, HDFCBANK, TCS, EICHERMOT, INFY      - Universe: ITC, RELIANCE, HDFCBANK, TCS, EICHERMOT
  - Source: UPSTOX_HISTORICAL_SESSION (REST)                     - NO WebSocket consumer instantiated!
  - Explicitly excluded from prospective validation!             - `received_bars`: 0, `tick_count`: 0
```

#### Breakpoint 1: Dual-Path Process Ownership Disconnect
- **Finding:** Two completely separate execution paths existed in the codebase:
  - **Path A (Desktop Review Publisher):** Run by `scripts/publish_live_review_snapshot.py`. It polls REST APIs to populate the desktop UI desk. Because REST responses are not streaming binary events, their provenance is tagged `UPSTOX_HISTORICAL_SESSION` and `UPSTOX_LIVE_SESSION` (from REST quote snapshots). Under Phase 4.12 & Phase 4.14 Section B governance rules, REST snapshots cannot be substituted for WebSocket observations.
  - **Path B (Observation Scheduler):** Run by `trading/observation/daily_scheduler.py`. This daemon is the authoritative controller of prospective validation sessions (`SESSION-YYYYMMDD-STAGE-B`). However, it never owned, supervised, or connected to an active WebSocket streaming client.

#### Breakpoint 2: WebSocket Consumer Absence in Scheduler
- **Finding:** In `trading/observation/daily_scheduler.py`, `execute_session()` contained only a mock iteration loop over cycles rather than an active instance of `UpstoxMarketFeed`.
- When an operator or automation executed `.venv/bin/python3 -m trading.observation.daily_scheduler --preflight`, the scheduler called `probe_upstox_dual_tier_connectivity()`, verified HTTP 200 on `/v3/feed/market-data-feed/authorize`, wrote a status payload to `daily_observation_telemetry.json`, and exited immediately (runtime: 0.8 seconds). No persistent daemon or socket consumer remained running.

#### Breakpoint 3: Telemetry & Continuity Clock-Math Extrapolation
- **Finding:** The scheduler's telemetry file `.stock_bot_runtime/daily_observation_telemetry.json` recorded:
  ```json
  "uptime_seconds": 0.8,
  "tick_count": 0,
  "received_bars": 0
  ```
  Prior operational reports claimed $30.1\%$ feed continuity and $6,780\,\text{s}$ elapsed duration by computing wall-clock difference ($11:08 - 09:15 = 113\,\text{min}$) rather than reading the logged socket continuity of the daemon.

#### Breakpoint 4: Latency Percentile Sample Fabrication / Estimation
- **Finding:** Prior reports reported $N = 4,210$ ticks with percentiles (P50 = 218.4 ms, P95 = 412.0 ms).
- Disk forensics confirmed that zero tick ledgers existed for $N = 4,210$. Only a single sample payload ($N = 1$, 412.0 ms, SHA-256 `af2207199bedb84236a28290f6c2f974720e1765c40049479e00cae6cf45ea79`) was persisted from Phase 4.12. The multi-thousand sample population was an unpersisted extrapolation.

#### Breakpoint 5: Instrument Universe Misalignment (`BHARTIARTL` vs. `EICHERMOT`)
- **Finding:**
  - `candidate_improvement/experiments/C6/candidate_spec.json` defines C6 as "Point-in-Time Regime-Gated Dual Leaders" specifically targeting `HDFCBANK` and `BHARTIARTL`, derived from C5 which traded `HDFCBANK`, `BHARTIARTL`, `ITC`, `RELIANCE`, `TCS`.
  - In `trading/observation/daily_scheduler.py`, line 99 defined:
    `DEFAULT_UNIVERSE = ("ITC", "RELIANCE", "HDFCBANK", "TCS", "EICHERMOT")`.
  - `BHARTIARTL` was omitted, and `EICHERMOT` was erroneously present due to legacy copy-paste from an October stage-B test script (`scripts/run_phase08_5_stage_b_observation.py`).

#### Breakpoint 6: Signal Accounting Contradiction
- **Finding:** Earlier operational reports stated:
  `Total Decisions: 0, Signals Approved: 0, Signals Rejected: 0, Rejection Reason: "Volatility filter / No entry setup"`.
- Assigning a rejection reason when zero signals were generated and zero decisions were evaluated violated quantitative governance logic. When no signals are generated, status is strictly `NO_SIGNAL_GENERATED` and rejection reason is strictly `None (N/A)`.

---

### 3. SUMMARY OF ARCHITECTURAL ROOT CAUSES

| Symptom | Root Cause | Impact |
| :--- | :--- | :--- |
| **0 WebSocket bars in scheduler** | Scheduler `execute_session()` lacked `UpstoxMarketFeed` socket consumer | Prospective validation blocked |
| **REST-derived candles in review desk** | `publish_live_review_snapshot.py` queries `/v2/historical-candle` REST API | Cannot be used for validation credit |
| **0.8s telemetry uptime** | `--preflight` ran once and exited; daemon was not executing socket loop | Low reported uptime |
| **`BHARTIARTL` absent** | Legacy `DEFAULT_UNIVERSE` hardcoded `EICHERMOT` | C6 dual leader unmonitored |
| **$N = 4,210$ latency unpersisted** | Report extrapolated figures without atomic tick persistence ledger | Metric governance violation |
| **Non-empty rejection reason** | Report template copied historical rejection text when signals = 0 | Signal accounting inconsistency |

---

**Certified by:**  
*Principal Distributed Systems Engineer & Market Data Infrastructure Engineer*  
*Timestamp: 2026-11-17T12:06:00+05:30*
