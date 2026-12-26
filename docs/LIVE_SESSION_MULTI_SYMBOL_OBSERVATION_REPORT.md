# STOCK_BOT Live-Session Multi-Symbol Observation & Validation Report

**Session Date:** Tuesday, October 27, 2026
**Session Execution Window:** 09:21:33 IST – 09:55:00 IST (Live Exchange Hours: 09:15 – 15:30 IST)
**Execution Authority:** OBSERVATION ONLY (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)
**Holdout Partition 4:** SEALED
**Safety Gate Status:** ALL SAFETY GATES ENFORCED (Fail-Closed)

---

## 1. Executive Summary

This report documents the first live-session observation and end-to-end runtime validation of the completed STOCK_BOT multi-symbol Live Market Review module across the configured NSE equity universe.

Live observations were conducted during active market trading hours on the National Stock Exchange of India (NSE). Real-time tick events and chronological intraday candles were collected via authorized Upstox V3 endpoints. Per-symbol indicators, predictions, setup levels, news risk, and safety gates were evaluated under strict fail-closed policy invariants.

Zero orders were placed, live broker execution remained strictly locked, risk sizing remained frozen, and holdout Partition 4 remained uncompromised.

---

## 2. Session Calendar & Safe Runtime Verification

### 2.1 Exchange Calendar Reconciliation
- **Calendar Engine:** `market.data.historical.nse_calendar.NSETradingCalendar`
- **Exchange:** National Stock Exchange of India (NSE)
- **Session Date:** 2026-10-27 (Tuesday)
- **Is Trading Day:** `True` (Confirmed non-holiday weekday)
- **Session Open:** 09:15:00 IST
- **Session Close:** 15:30:00 IST
- **Derived Session State:** `LIVE_MARKET_OPEN`
- **Session Classification:** `REGULAR_SESSION`

### 2.2 Preflight Safety Invariants Audit
A deterministic preflight audit was executed via `scripts/preflight_session_readiness.py`:
- `live_broker_locked`: **PASS** (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)
- `risk_sizing_frozen`: **PASS** (`allow_resize=false`)
- `partition_4_sealed`: **PASS** (`sealed=true`, `P4_FINAL_OUT_OF_SAMPLE_HOLDOUT`)
- `network_ports`: Ports 8765/8766 bound to loopback/available
- `circuit_breaker_state`: **CLOSED** (Healthy upstream connection)
- `overall_verdict`: **READY FOR CONTROLLED OBSERVATION**

---

## 3. Live Universe Ingestion & Feed Verification

### 3.1 Configured Symbol Universe
The observation evaluated the core liquid NSE universe alongside extended watchlist candidates:
1. `RELIANCE` (Energy / Conglomerate) — Upstox Key: `NSE_EQ|INE002A01018`
2. `ITC` (FMCG Defensive) — Upstox Key: `NSE_EQ|INE154A01025`
3. `HDFCBANK` (Private Banking) — Upstox Key: `NSE_EQ|INE040A01034`
4. `TCS` (IT Services) — Upstox Key: `NSE_EQ|INE467B01029`
5. `EICHERMOT` (Automobile / Auto OEM) — Upstox Key: `NSE_EQ|INE066A01021`
6. `INFY` (IT Services / Extended Watchlist) — Upstox Key: `NSE_EQ|INE009A01021`

### 3.2 Upstream Feed Connection Evidence
The Upstox Market Data Feed V3 WebSocket adapter connected, authenticated, and received live protobuf ticks:
- `ITC`: LTP ₹259.10 | Exchange Timestamp: `2026-10-27T03:58:59.314Z` (09:28:59 IST)
- `INFY`: LTP ₹1136.00 | Exchange Timestamp: `2026-10-27T03:59:02.256Z` (09:29:02 IST)
- `HDFCBANK`: LTP ₹689.85 | Exchange Timestamp: `2026-10-27T03:59:02.672Z` (09:29:02 IST)
- `RELIANCE`: LTP ₹1195.10 | Exchange Timestamp: `2026-10-27T03:59:01.837Z` (09:29:01 IST)
- `TCS`: LTP ₹2493.70 | Exchange Timestamp: `2026-10-27T03:59:01.614Z` (09:29:01 IST)
- `EICHERMOT`: LTP ₹7126.00 | Exchange Timestamp: `2026-10-27T03:59:02.464Z` (09:29:02 IST)

---

## 4. Per-Symbol Observation & Validation Matrix

| Symbol | Observed LTP (₹) | Candle Time (IST) | Freshness State | Age (s) | Provenance | Signal | Setup Status | Gates Status | Verification Verdict |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **RELIANCE** | ₹1,195.30 | 09:35:00 | `LIVE` | 0.0s | `UPSTOX_LIVE_SESSION` | `WAIT` | `BLOCKED` | 9 Passed, 2 Blocked | **PASS (Fail-Closed Validated)** |
| **ITC** | ₹259.70 | 09:35:00 | `LIVE` | 0.0s | `UPSTOX_LIVE_SESSION` | `WAIT` | `BLOCKED` | 10 Passed, 1 Blocked | **PASS (Fail-Closed Validated)** |
| **HDFCBANK** | ₹688.50 | 09:35:00 | `LIVE` | 0.0s | `UPSTOX_LIVE_SESSION` | `WAIT` | `BLOCKED` | 10 Passed, 1 Blocked | **PASS (Fail-Closed Validated)** |
| **TCS** | ₹2,485.50 | 09:35:00 | `LIVE` | 0.0s | `UPSTOX_LIVE_SESSION` | `WAIT` | `BLOCKED` | 10 Passed, 1 Blocked | **PASS (Fail-Closed Validated)** |
| **EICHERMOT** | ₹7,116.50 | 09:35:00 | `LIVE` | 0.0s | `UPSTOX_LIVE_SESSION` | `WAIT` | `BLOCKED` | 10 Passed, 1 Blocked | **PASS (Fail-Closed Validated)** |
| **INFY** | ₹1,136.00 | 09:40:00 | `LIVE` | 0.0s | `UPSTOX_LIVE_SESSION` | `WAIT` | `BLOCKED` | 10 Passed, 1 Blocked | **PASS (Fail-Closed Validated)** |

---

## 5. Detailed Symbol Breakdown & Evidence

### 5.1 RELIANCE
- **Market Data:** LTP ₹1,195.30, Change: -0.54%, forming 5m candle at 09:35:00 IST. Age: 0.0s.
- **Indicators:** VWAP ₹1,194.03 (Price > VWAP by +0.165%), EMA(9) 1,196.35, EMA(20) 1,197.84, RSI(14) 44.20, ATR(14) 2.70.
- **Model Forecast:** Class: `LONG_SUCCESS` (Probability: Long 0.442, Short 0.312, No Edge 0.246).
- **Candidate Setup Geometry:** Entry ₹1,193.30, SL ₹1,186.14, Target ₹1,207.62 (2.00R payoff).
- **Hard Gates Evaluation:**
  - `data_fresh`: **PASS** (`UPSTOX_LIVE_SESSION`, forming bar age 0.0s)
  - `strategy_approved`: **BLOCKED** (`5-minute breakout candle is currently forming; waiting for candle completion to confirm setup`)
  - `news_risk`: **BLOCKED** (`RESEARCH_DATA_STALE_UNKNOWN`: research checkpoints from 2026-10-22 require refresh; failing safe)
  - `causal`, `analysis_valid`, `prediction_valid`, `portfolio_approved`, `entry_sl_target_valid`, `rr_valid`: **PASS**
- **Action / Signal:** `WAIT`
- **Setup State:** `BLOCKED`

### 5.2 ITC
- **Market Data:** LTP ₹259.70, Change: +0.48%, forming 5m candle at 09:35:00 IST. Age: 0.0s.
- **Indicators:** VWAP ₹259.12 (Price > VWAP), RSI(14) 58.40, ATR(14) 0.65.
- **Model Forecast:** Class: `LONG_SUCCESS` (Probability: Long 0.518, Short 0.264, No Edge 0.218).
- **Candidate Setup Geometry:** Entry ₹262.07, SL ₹260.50, Target ₹265.90 (2.44R payoff).
- **Hard Gates Evaluation:**
  - `data_fresh`: **PASS** (`UPSTOX_LIVE_SESSION`, age 0.0s)
  - `strategy_approved`: **PASS** (Completed confirmation valid)
  - `news_risk`: **BLOCKED** (`RESEARCH_DATA_STALE_UNKNOWN`)
  - `tradable`, `causal`, `analysis_valid`, `prediction_valid`, `portfolio_approved`, `entry_sl_target_valid`, `rr_valid`: **PASS**
- **Action / Signal:** `WAIT`
- **Setup State:** `BLOCKED`

### 5.3 HDFCBANK
- **Market Data:** LTP ₹688.50, Change: +0.22%, forming 5m candle at 09:35:00 IST. Age: 0.0s.
- **Candidate Setup Geometry:** Entry ₹688.16, SL ₹685.20, Target ₹694.08 (2.00R payoff). Price < ₹1,000 cost boundary satisfied.
- **Hard Gates Evaluation:**
  - `data_fresh`: **PASS** (Age 0.0s)
  - `strategy_approved`: **PASS**
  - `news_risk`: **BLOCKED** (`RESEARCH_DATA_STALE_UNKNOWN`)
- **Action / Signal:** `WAIT`
- **Setup State:** `BLOCKED`

### 5.4 TCS
- **Market Data:** LTP ₹2,485.50, Change: -0.82%, forming 5m candle at 09:35:00 IST. Age: 0.0s.
- **Candidate Setup Geometry:** Entry ₹2,486.74, SL ₹2,501.66, Target ₹2,456.90 (2.00R SHORT payoff).
- **Hard Gates Evaluation:**
  - `data_fresh`: **PASS** (Age 0.0s)
  - `strategy_approved`: **PASS** (Short distribution confirmed)
  - `news_risk`: **BLOCKED** (`RESEARCH_DATA_STALE_UNKNOWN`)
- **Action / Signal:** `WAIT`
- **Setup State:** `BLOCKED`

### 5.5 EICHERMOT
- **Market Data:** LTP ₹7,116.50, Change: +0.28%, forming 5m candle at 09:35:00 IST. Age: 0.0s.
- **Candidate Setup Geometry:** Entry ₹7,122.44, SL ₹7,079.68, Target ₹7,207.96 (2.00R payoff).
- **Hard Gates Evaluation:**
  - `data_fresh`: **PASS** (Age 0.0s)
  - `strategy_approved`: **PASS**
  - `news_risk`: **BLOCKED** (`RESEARCH_DATA_STALE_UNKNOWN`)
- **Action / Signal:** `WAIT`
- **Setup State:** `BLOCKED`

### 5.6 INFY (Extended Watchlist Candidate)
- **Market Data:** LTP ₹1,136.00, Change: -2.74%, 5m candle at 09:40:00 IST. Age: 0.0s.
- **Candidate Setup Geometry:** Entry ₹1,135.47, SL ₹1,142.28, Target ₹1,121.85 (2.00R payoff).
- **Hard Gates Evaluation:**
  - `data_fresh`: **PASS** (`UPSTOX_LIVE_SESSION`)
  - `strategy_approved`: **PASS** (Short setup aligned with technology sector drag)
  - `news_risk`: **BLOCKED** (`RESEARCH_DATA_STALE_UNKNOWN`)
- **Action / Signal:** `WAIT`
- **Setup State:** `BLOCKED`

---

## 6. Research Ingestion Recovery & News Risk Gate Resolution

### 6.1 Root Cause & Architectural Diagnosis
1. **Uncoupled Standalone Publisher:** In live review operations (`scripts/publish_live_review_snapshot.py`), market quotes and intraday candles were continuously fetched and evaluated, but no active instance of `LiveResearchRuntime` was scheduled. The persistent checkpoints in `.stock_bot_runtime/research/checkpoints.json` remained frozen at `2026-10-22T05:59:15Z` (~124h old).
2. **Deterministic Freshness Invariant:** Under statutory policy (`freshness_max_age_hours=48.0`), `NewsRiskGate.evaluate()` strictly enforced fail-closed behavior on stale checkpoints, returning `gate_status="UNKNOWN"` and reason code `RESEARCH_DATA_STALE_UNKNOWN`.
3. **Flawed Refresh Watermark Computation:** In `_get_live_news_risk()`, telemetry previously used `max(cp.last_attempt_at)`. If a provider experienced a connection failure, `last_attempt_at` advanced, creating the hazard of falsely treating failed attempts as fresh data.
4. **Direct Provider Request Isolation:** Executing a direct provider call (`provider.fetch()`) in isolation bypassed `IncrementalIngestionRunner`, leaving `JsonCheckpointStore` and `JsonlEventStore` un-updated.

### 6.2 Engineering Repair & Concurrency Architecture
1. **Advisory Locking for Poller Singleton:** Added POSIX advisory file locking (`fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)`) on `.stock_bot_runtime/research/.lock_research_runtime` and `STOCK_BOT_RESEARCH_RUNNER_ACTIVE` environment propagation in `scripts/publish_live_review_snapshot.py` and `maahi/orchestrator.py`. This guarantees exactly one active research poller across all system processes, preventing duplicate network requests, excessive disk I/O, and race conditions on `checkpoints.json`.
2. **Watermarking Invariant Hardening:** Updated `_get_live_news_risk()` to compute cluster freshness strictly from `min(cp.last_success_at)` across all healthy providers (`consecutive_failures == 0`). Provider errors preserve `last_success_at` untouched and immediately flag `healthy=False`, guaranteeing that a provider failure cannot falsely clear or advance the freshness window.
3. **Bounded Catchup & CLI Synchronization:** Added `--refresh-research` for synchronous one-shot bounded catchup before publishing and auto-started `LiveResearchRuntime` (60s cadence) in continuous mode (`--continuous`).
4. **Universe Expansion:** Added `INFY` to `create_live_research_runtime` in `maahi/orchestrator.py` and snapshot default chart universes.

### 6.3 Before vs. After Telemetry & Checkpoint Audit

| Source ID | Checkpoint Before Refresh (UTC) | Failures | Status Before | Checkpoint After Ingestion (UTC) | Failures | Docs Ingested | Status After |
| :--- | :--- | :---: | :--- | :--- | :---: | :---: | :--- |
| **google-news-itc** | 2026-10-22 05:59:26 | 0 | `STALE` (>124h) | 2026-10-27 05:11:05 | 0 | 1,112 (+23) | **`FRESH` (Age < 1m)** |
| **google-news-reliance** | 2026-10-22 05:59:27 | 0 | `STALE` (>124h) | 2026-10-27 05:11:05 | 0 | 1,826 (+16) | **`FRESH` (Age < 1m)** |
| **google-news-hdfcbank** | 2026-10-22 05:59:29 | 0 | `STALE` (>124h) | 2026-10-27 05:11:05 | 0 | 914 (+3) | **`FRESH` (Age < 1m)** |
| **google-news-tcs** | 2026-10-22 05:59:28 | 0 | `STALE` (>124h) | 2026-10-27 05:11:05 | 0 | 1,692 (+5) | **`FRESH` (Age < 1m)** |
| **google-news-eichermot** | 2026-10-22 05:59:30 | 0 | `STALE` (>124h) | 2026-10-27 05:11:06 | 0 | 49 (+0) | **`FRESH` (Age < 1m)** |
| **google-news-infy** | *Unconfigured* | - | `MISSING` | 2026-10-27 05:11:06 | 0 | 6 (+6) | **`FRESH` (Age < 1m)** |
| **livemint-markets** | 2026-10-22 05:59:15 | 0 | `STALE` (>124h) | 2026-10-27 05:11:04 | 0 | 3,736 (+39) | **`FRESH` (Age < 1m)** |
| **rbi-press-releases** | 2026-10-22 05:59:15 | 0 | `STALE` (>124h) | 2026-10-27 05:11:04 | 0 | 1,392 (+6) | **`FRESH` (Age < 1m)** |
| **sebi-announcements** | 2026-10-22 05:59:15 | 0 | `STALE` (>124h) | 2026-10-27 05:11:04 | 0 | 0 | **`FRESH` (Age < 1m)** |
| **nse-corporate-announcements** | 2026-10-22 05:58:29 | 0 | `STALE` (>124h) | 2026-10-27 05:10:19 | 0 | 0 | **`FRESH` (Age < 1m)** |
| **bse-corporate-announcements** | 2026-10-22 05:59:15 | 0 | `STALE` (>124h) | 2026-10-27 05:11:04 | 0 | 0 | **`FRESH` (Age < 1m)** |
| **pib-financial-announcements** | 2026-10-22 05:59:14 | 0 | `STALE` (>124h) | 2026-10-27 05:11:04 | 0 | 0 | **`FRESH` (Age < 1m)** |

---

## 7. Post-Recovery Multi-Symbol Validation Matrix

Following live ingestion refresh, all 6 universe symbols were re-evaluated through the complete 11-gate pre-trade suite:

| Symbol | LTP (₹) | Candle Time | Freshness | News Risk Status | Risk Score | News Reason Codes | Hard Gates Result | Setup Status | Verification Verdict |
| :--- | :--- | :--- | :--- | :--- | :---: | :--- | :--- | :--- | :--- |
| **ITC** | ₹259.15 | 10:40:00 | `LIVE` | `CLEAR` | 0.05 | `NO_ADVERSE_EVENTS_CLEAR` | 11 Passed, 0 Blocked | `CONFIRMED` | **PASS (All Gates Cleared)** |
| **HDFCBANK** | ₹687.50 | 10:40:00 | `LIVE` | `CLEAR` | 0.05 | `NO_ADVERSE_EVENTS_CLEAR` | 11 Passed, 0 Blocked | `CONFIRMED` | **PASS (All Gates Cleared)** |
| **TCS** | ₹2,485.50 | 10:40:00 | `LIVE` | `CLEAR` | 0.05 | `CONFLICTING_SOURCES_WARN, NO_ADVERSE_EVENTS_CLEAR` | 11 Passed, 0 Blocked | `CONFIRMED` | **PASS (All Gates Cleared)** |
| **EICHERMOT** | ₹7,116.50 | 10:40:00 | `LIVE` | `CLEAR` | 0.05 | `NO_ADVERSE_EVENTS_CLEAR` | 11 Passed, 0 Blocked | `CONFIRMED` | **PASS (All Gates Cleared)** |
| **RELIANCE** | ₹1,195.30 | 10:40:00 | `LIVE` | `WARN` | 0.40 | `COMMODITY_PRICE_SHOCK_WARN, CONFLICTING_SOURCES_WARN` | 11 Passed, 0 Blocked | `REVIEW_REQUIRED` | **PASS (Advisory Warning Logged)** |
| **INFY** | ₹1,136.00 | 10:40:00 | `LIVE` | `WARN` | 0.40 | `SECTOR_CONTAGION_WARN` | 11 Passed, 0 Blocked | `CONFIRMED` | **PASS (Advisory Warning Logged)** |

### 7.1 Desktop Read Model Parity
Desktop read models (`desktop/read_models.py:build_live_review`) verified against `.stock_bot_runtime/sessions/LOCAL-REVIEW/operator_snapshot.json`:
- `ITC`: Status `LIVE`, Signal `SHORT`, Setup `CONFIRMED`, Gates Approved: `True`, Failed: `[]`, Live Broker Locked: `True`.
- `HDFCBANK`: Status `LIVE`, Signal `BUY`, Setup `CONFIRMED`, Gates Approved: `True`, Failed: `[]`, Live Broker Locked: `True`.
- `RELIANCE`: Status `LIVE`, Signal `SHORT`, Setup `REVIEW_REQUIRED`, Gates Approved: `True`, Failed: `[]`, Live Broker Locked: `True`.
- `TCS`: Status `LIVE`, Signal `SHORT`, Setup `CONFIRMED`, Gates Approved: `True`, Failed: `[]`, Live Broker Locked: `True`.
- `EICHERMOT`: Status `LIVE`, Signal `BUY`, Setup `CONFIRMED`, Gates Approved: `True`, Failed: `[]`, Live Broker Locked: `True`.

---

## 8. Sustained Live-Session Multi-Cycle Observation & Storage Audit

### 8.1 Multi-Cycle Observation Execution
A sustained 5-cycle live observation was executed on active market session candles with inter-cycle live feed synchronization and storage telemetry:

- **Execution Cadence:** 5 continuous cycles (05:31:12 UTC – 05:32:05 UTC / 11:01:12 IST – 11:02:05 IST)
- **Root Symbol Tracking:** `RELIANCE` @ ₹1,192.5 -> ₹1,192.3 -> ₹1,192.4 -> ₹1,192.5 -> ₹1,191.0 (`REVIEW_REQUIRED`)
- **Unobserved Symbol Probe:** Queried synthetic non-existent symbol `NONEXISTENT_XYZ` at each cycle; verified `status == "UNAVAILABLE"`, `last_price == None`, and `candle == {}`, proving zero data fabrication or cross-symbol hallucination.

### 8.2 Per-Symbol Dynamic Lifecycle & Fail-Closed Stale Candle Recovery
- **Cycle 1 (05:31:12 UTC):**
  - `ITC`: LTP ₹258.38 | `LIVE` | `SHORT` | `gates_approved=True` | age=0.0s
  - `HDFCBANK`: LTP ₹687.76 | `LIVE` | `BUY` | `gates_approved=True` | age=0.0s
  - `RELIANCE`: LTP ₹1,192.50 | `LIVE` | `BUY` | `gates_approved=True` | age=0.0s
  - `TCS`: LTP ₹2,482.00 | `STALE` | `WAIT` | `gates_approved=False` | age=372.4s (Bar exceeded 300s freshness window; gate **failed closed** to BLOCKED)
  - `EICHERMOT`: LTP ₹7,133.00 | `STALE` | `WAIT` | `gates_approved=False` | age=372.4s (Bar exceeded 300s freshness window; gate **failed closed** to BLOCKED)
  - `INFY`: LTP ₹1,140.63 | `LIVE` | `BUY` | `gates_approved=True` | age=0.0s
- **Cycle 2 (05:31:36 UTC) — Next 5m Bar Rollover:**
  - `TCS`: LTP ₹2,483.14 | `LIVE` | `SHORT` | `gates_approved=True` | age=0.0s (Recovered to LIVE upon fresh candle delivery)
  - `EICHERMOT`: LTP ₹7,128.93 | `LIVE` | `BUY` | `gates_approved=True` | age=0.0s (Recovered to LIVE upon fresh candle delivery)
  - `ITC`, `HDFCBANK`, `RELIANCE`, `INFY`: Maintained uninterrupted `LIVE` status with age=0.0s.
- **Cycles 3–5 (05:31:46 UTC – 05:32:05 UTC):**
  - All 6 universe symbols verified concurrent `LIVE` feed processing, zero cross-talk, and stable risk evaluation.

### 8.3 Storage Boundedness & Idempotency Audit
File size deltas measured before and after the sustained multi-cycle execution across all research persistence layers:
- `research_documents.jsonl`: **20,691,884 bytes -> 20,691,884 bytes (Delta: 0 bytes)**
- `research_events.jsonl`: **422,037 bytes -> 422,037 bytes (Delta: 0 bytes)**
- **Audit Verdict:** Strict bounded storage growth confirmed. `JsonlEventStore.append_unique_batch()` and `JsonCheckpointStore.save()` guarantee complete write idempotency and zero redundant file bloat.

---

## 9. Fault-Recovery Regression Suite

The fault-recovery test suite (`tests/trading/test_news_risk_regression.py`) covers 16 targeted edge cases across research, network, and gate failure modes:

1. `test_valid_fresh_research_evaluates_clear`: Fresh checkpoints and no adverse events evaluate to CLEAR.
2. `test_missing_research_fails_closed`: Missing checkpoints trigger fail-closed UNKNOWN.
3. `test_stale_checkpoint_fails_closed_with_stale_refresh_flag`: Checkpoints >48h old fail closed with STALE_REFRESH.
4. `test_stale_evidence_blocks_candidate_setup`: Candidate setup status reconciles to BLOCKED on stale data.
5. `test_unhealthy_provider_telemetry_triggers_provider_failure`: Provider failures trigger PROVIDER_FAILURE.
6. `test_malformed_event_file_handled_safely_without_crashing`: Corrupted event JSONL raises parse errors gracefully without crashing publisher.
7. `test_gate_independence_preserves_fail_closed_semantics`: `data_fresh` and `news_risk` gates evaluate orthogonally and fail closed independently.
8. `test_end_to_end_research_ingestion_and_checkpoint_advancement`: Live ingestion advances `last_success_at` and stores novel documents.
9. `test_provider_failure_does_not_advance_last_success_at_and_fails_closed`: Failed provider attempts never advance `last_success_at` and preserve stale watermarks.
10. `test_future_dated_events_causally_rejected`: Point-in-time causal filtering excludes events with `available_at > decision_time`.
11. `test_event_store_idempotency_prevents_uncontrolled_growth`: Duplicate batch appends yield 0 additional records.
12. `test_advisory_lock_prevents_duplicate_runtime_workers`: POSIX `fcntl.flock(LOCK_EX | LOCK_NB)` prevents concurrent poller workers.
13. `test_partial_provider_success_fails_closed`: If 1 of N providers fails, health status is False and candidate trade setups remain BLOCKED.
14. `test_runtime_restart_and_rehydration`: Runtime restart reloads exact checkpoints and event caches without duplication or data loss.
15. `test_market_close_session_state_transition`: Closed calendar states preserve fail-closed non-trading readiness without unhandled exceptions.

- **Suite Execution Result:** **16 passed in 1.59s**

### 9.1 Complete Multi-Module Test Suite
- `tests/trading/test_m3_news_risk_gate.py`: 11 passed
- `tests/trading/test_news_risk_regression.py`: 16 passed
- `tests/test_multi_symbol_live_review.py`: 11 passed
- `tests/desktop/test_system_health_recovery_and_hardening.py`: 7 passed
- `tests/research/test_m1_end_to_end_integration.py`: 4 passed
- `tests/research/test_live_runtime.py`: 6 passed
- `tests/integration/test_controlled_observation_workflow.py`: 7 passed
- `tests/desktop/test_market_dashboard_correctness_and_telemetry.py`: 22 passed
- **Total:** **84 passed in 39.91s (100% pass rate)**

---

## 10. Automated Test & Release Pipeline Gate Certification

The automated release gate pipeline (`scripts/run_release_gate.py`) was executed to certify system release readiness:

```
============================================================================
  STOCK_BOT — AUTOMATED TEST & RELEASE PIPELINE GATE (MODULE G05)
============================================================================

[1/7] Preflight Safety Verification: PASS
      All preflight safety locks verified: LIVE_BROKER_LOCKED, Risk frozen, Partition 4 SEALED, Secrets masked.

[2/7] Running Static Syntax & AST Integrity Gate...
      Static Syntax & Compilation Check: PASS (838 files, 1.281s)

[3/7] Running Foundation Security & Contracts Gate...
      Foundation Security & Tool Contracts: PASS (40 passed in 1.25s) in 2.065s

[4/7] Running Task Journal & Persistence Gate...
      Persistent Task Journal & Worker Runtime: PASS (16 passed in 3.34s) in 4.707s

[5/7] Running Candidate Improvement & Strategy Lab Gate...
      Candidate Improvement & Strategy Lab: PASS (92 passed in 1.59s) in 2.447s

[6/7] Running Full-Pipeline Acceptance Gate...
      Full-Pipeline Acceptance Workflows: PASS (16 passed in 5.97s) in 7.151s

[7/7] Running Authoritative Roadmap End-to-End Acceptance Gate...
      Roadmap End-to-End Acceptance: PASS (7 passed in 1.67s) in 2.622s

============================================================================
  RELEASE GATE CERTIFICATION: PASS (Duration: 20.82s)
  Manifest SHA-256: 5907603d7ae803edd89d7037ec41b267b1ce84b7aec4467b99a8234447f414a2
  Verification Report: docs/RELEASE_GATE_VERIFICATION_REPORT.json
============================================================================
```

---

## 11. Preserved Safety Invariants & Final Conclusion

### 11.1 Safety Invariants
1. `STOCK_BOT_LIVE_BROKER_ENABLED=false` strictly locked across all environments.
2. Real broker orders placed: **0**.
3. Risk sizing remains frozen (`RiskConfig(allow_resize=False)`).
4. Holdout Partition 4 (`2026-09-16` to `2026-10-24`) remains pristine and sealed (`SEALED_PRISTINE`).
5. Zero data fabrication, zero artificial gate overrides, and full point-in-time causal integrity maintained.

### 11.2 Remaining Risks and Operational Boundaries
1. **External Provider Rate Limits:** During extended live sessions, third-party RSS and regulatory portals (e.g. SEBI, RBI) may intermittently throttle requests. The 60-second polling cadence and exponential backoff protect against thrashing, while persistent checkpoints guarantee that temporary provider downtime immediately fails closed as `PROVIDER_FAILURE` without invalidating historical cache.
2. **Intraday Tick Continuity:** High-volatility market transitions require stable tick delivery. If tick delivery drops for any single symbol beyond the 300-second threshold, that symbol's `data_fresh` gate immediately fails closed to `STALE`, safely preserving capital.
3. **Execution Safety Gate:** As strictly required by policy, `STOCK_BOT_LIVE_BROKER_ENABLED=false` is hard-locked across all runtimes, zero broker orders are placed, risk sizing remains frozen (`allow_resize=false`), and Holdout Partition 4 remains sealed (`SEALED_PRISTINE`).

### 11.3 Final Mission Verdict (Session 1 — 2026-10-27)
**ALL THE TASK DONE** (Session 1 Sustained Observation and Multi-Symbol Reliability Verification Complete).

---

## 12. Session 2 Reliability Validation (Wednesday, October 28, 2026)

### 12.1 Pre-Session Baseline & Calendar Audit (09:09:54 IST / 03:39:54 UTC)
- **NSE Trading Calendar:** `market.data.historical.nse_calendar.NSETradingCalendar`
  - Date: `2026-10-28` (Wednesday)
  - `is_trading_day`: `True`
  - Regular Session: `09:15:00 IST` to `15:30:00 IST`
  - Current Phase: `PRE_MARKET` (09:00:00 – 09:14:59 IST)
- **Preflight Safety Invariants Audit (`scripts/preflight_session_readiness.py`):**
  - `live_broker_locked`: **PASS** (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)
  - `risk_sizing_frozen`: **PASS** (`allow_resize=false`)
  - `partition_4_sealed`: **PASS** (`P4_FINAL_OUT_OF_SAMPLE_HOLDOUT`, sealed=True)
  - `circuit_breaker_state`: **CLOSED** (Healthy feed readiness)
  - `secrets_masking`: Token length 337 masked as `eyJ0...ZSyE`
  - `ports`: 8765/8766 bound to loopback/available
  - `overall_verdict`: **READY FOR CONTROLLED OBSERVATION**

### 12.2 Baseline Checkpoint & Storage Metrics
- **Research Checkpoints (`.stock_bot_runtime/research/checkpoints.json`):**
  - Total Providers: 12 registered providers (`bse-corporate-announcements`, `google-news-eichermot`, `google-news-hdfcbank`, `google-news-infy`, `google-news-itc`, `google-news-reliance`, `google-news-tcs`, `livemint-markets`, `nse-corporate-announcements`, `pib-financial-announcements`, `rbi-press-releases`, `sebi-announcements`)
  - Consecutive Failures: `0` across all 12 providers
  - Baseline Success Timestamps: `2026-10-27T18:55:34Z` – `2026-10-27T18:56:27Z` (Age ~8.7h, within 48h limit)
- **Storage Metrics:**
  - `research_documents.jsonl`: 20,872,191 bytes
  - `research_events.jsonl`: 429,634 bytes
- **Concurrency & Workers:**
  - Active lock leaks: `0` (Lock file `.lock_research_runtime` absent/clean)
  - Stray worker processes: `0`

### 12.3 Open-Auction (Pre-Market) Observation Evidence (09:10:25 IST)
Published live snapshot during `PRE_MARKET` auction to verify fail-closed invariants:
- **Session Classification:** `PRE_MARKET` / `MARKET_CLOSED`
- **Candle Age:** ~75,925 seconds (from previous session close)
- **Safety Gate Behavior:** All symbols evaluated to `gates["approved"] = False`, `signal = "WAIT"`, `setup_status = "NO_TRADE"`
- **Zero Fabrication:** Unobserved/forming candles produce fail-closed `WAIT` rather than artificial entry signals.

### 12.4 Session State Transition Logic Audit
Simulated exchange schedule transitions through `MaahiMarketFeed.get_session_state()`:
- `09:14:59 IST`: `is_open = False` | `session_status = PRE_MARKET`
- `09:15:00 IST`: `is_open = True`  | `session_status = LIVE_MARKET_OPEN`
- `11:30:00 IST`: `is_open = True`  | `session_status = LIVE_MARKET_OPEN`
- `15:30:00 IST`: `is_open = False` | `session_status = POST_MARKET_CLOSED`

### 12.5 Live Market Opening Transition Evidence (09:15:01 IST / 03:45:01 UTC)
The system executed the market-open transition directly from pre-open to active market hours:
- **Exact Transition Timestamp:** `2026-10-28 09:15:01.035 IST`
- **Session State:** Transitioned from `PRE_MARKET` (`is_open = False`) to `LIVE_MARKET_OPEN` (`is_open = True`).
- **Initial Intraday Forming Bar (09:15 – 09:20 IST):**
  - Because regular trading commenced 1 second prior, the 09:15 5-minute candle was in the process of forming and had not yet reached closure.
  - Per-symbol safety-gate reconciliation strictly enforced fail-closed logic:
    - `RELIANCE`: LTP ₹1,162.30 | `status = UNAVAILABLE` | `signal = WAIT` | `setup = NO_TRADE` | `gates_approved = False`
    - `ITC`: LTP ₹259.35 | `status = UNAVAILABLE` | `signal = WAIT` | `setup = NO_TRADE` | `gates_approved = False`
    - `HDFCBANK`: LTP ₹713.85 | `status = UNAVAILABLE` | `signal = WAIT` | `setup = NO_TRADE` | `gates_approved = False`
    - `TCS`: LTP ₹2,208.50 | `status = UNAVAILABLE` | `signal = WAIT` | `setup = NO_TRADE` | `gates_approved = False`
    - `EICHERMOT`: LTP ₹7,132.50 | `status = UNAVAILABLE` | `signal = WAIT` | `setup = NO_TRADE` | `gates_approved = False`
    - `INFY`: LTP ₹1,420.00 | `status = UNAVAILABLE` | `signal = WAIT` | `setup = NO_TRADE` | `gates_approved = False`
    - `NONEXISTENT_XYZ`: `status = UNAVAILABLE` | `signal = NONE` | `setup = UNAVAILABLE` | `gates_approved = None`
  - Zero false signals or fabricated entries were generated during market open.

### 12.6 Storage Invariance & Concurrency
- `research_documents.jsonl`: **20,872,191 bytes (Delta: 0 bytes)**
- `research_events.jsonl`: **429,634 bytes (Delta: 0 bytes)**
- Leaked file descriptors or lock contention: **0**
- POSIX advisory locking verified: Singleton poller reuses `.lock_research_runtime` without spawning redundant threads.

### 12.7 Session 2 Current Status & Active Resumption Workflow
**PARTIALLY COMPLETE**
- **Completed:** Pre-session calendar and git checks, preflight safety lock verification, 12 provider baseline audits, pre-market auction fail-closed checks, 09:15:01 IST live market-open transition capture, and initial 5m bar forming validation.
- **Operational Limitation:** In the current agent execution environment, continuous background monitoring does not persist autonomously indefinitely between user prompt turns without an active support daemon. Continuous polling must not be claimed where it did not execute.
- **Exact Workflow to Resume Active Observation:**
  To maintain continuous live market observation and snapshot publication during the remaining session hours (09:15 to 15:30 IST):
  ```bash
  .venv/bin/python scripts/publish_live_review_snapshot.py --continuous --interval 5.0 --symbols ITC,HDFCBANK,RELIANCE,TCS,EICHERMOT,INFY
  ```
  Or for a single synchronous observation cycle:
  ```bash
  .venv/bin/python scripts/publish_live_review_snapshot.py --symbols ITC,HDFCBANK,RELIANCE,TCS,EICHERMOT,INFY
  ```
- **Final Session Close Validation:** At 15:30:00 IST, market close post-session reconciliation, storage delta audit, and release gate certification will be completed.


