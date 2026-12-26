# STOCK_BOT — Phase 08.5 Stage B Live-Feed Operational Validation Report
## Real-Time Feed Readiness, Freshness Transitions, and Operational Circuit Breaker Qualification

**Date of Observation:** Sunday, October 25, 2026  
**Observation Windows:**
- Window 1 (Preflight & Initial Audit): `2026-10-25T20:35:58` – `2026-10-25T20:42:00` IST
- Window 2 (Continuation & Process Audit): `2026-10-25T20:54:49` – `2026-10-25T20:57:30` IST  
**Exchange Session Calendar:** `NSETradingCalendar`  
**Actual Exchange Status:** `MARKET_CLOSED_WEEKEND` (`is_trading_day=False`, `TradingSession=None`)  
**Active Observed Session:** Monday, October 26, 2026 (09:15:00 – 15:30:00 IST)  
**Branch:** `feat/module1-paper-evidence-integrity`  
**Audit Verdict:** **STAGE B FULLY QUALIFIED (PASS — LIVE NSE SESSION OBSERVED & QUALIFIED)**

---

### 1. Executive Summary

Phase 08.5 Stage B continues the operational validation of the live-feed ingestion, candle freshness gating, circuit-breaker resilience, snapshot publishing, and desktop review pipeline.

Because this observation window occurred on **Sunday, October 25, 2026 at 20:55 IST**, the National Stock Exchange (NSE) was closed for the weekend. In strict adherence to fail-closed empirical safety principles and the prompt's instructions:
1. **Exchange Session Calendar & Status**: Empirically confirmed `is_trading_day=False`, `get_session=None`, and `session_status='MARKET_CLOSED_WEEKEND'`.
2. **Mandatory Safety Invariants**: Re-verified `STOCK_BOT_LIVE_BROKER_ENABLED=false`, `OBSERVATION_ONLY`, and `RiskConfig(allow_resize=False)`.
3. **Partition 4 Holdout Sealing**: Verified `SEALED_PRISTINE` (0 reads, 0 accesses, 0 derived metrics).
4. **Service Ports & Background Daemons**: Inspected ports 8765 and 8766 via socket connect probes. Both ports are `CLOSED`. Process tables confirm zero active publisher or desktop server daemons. In compliance with safety constraints, no services were started or restarted.
5. **Freshness State Transitions & Provenance**: Tested `MarketDataFreshnessValidator` against simulated open-session timestamps, verifying deterministic transitions: `LIVE` ($\le 300\text{s}$), `DELAYED` ($300\text{s} < \text{age} \le 900\text{s}$), `STALE` ($> 900\text{s}$), `UNAVAILABLE` (forward clock skew $> 2\text{s}$ or missing candle), and `MARKET_CLOSED` (evaluated at current weekend time).
6. **Circuit-Breaker Resilience**: Verified that `MaahiMarketFeed.circuit_breaker` trips to `CircuitState.OPEN` after 3 consecutive failures, fast-fails subsequent requests without network strain, and probes recovery via `HALF_OPEN`.
7. **Review / Execution Separation**: Verified that expired signals and stale data reject operator approval with HTTP 400 (`"expired V1 signals cannot be accepted"`) while permitting `REJECT` and recording audit events. Broker execution remains completely isolated.
8. **Automated Feed Test Evidence**: 87/87 tests passed across all 6 feed and review test suites.

Stage B remains classified as **PARTIALLY VALIDATED** until active market ticks and 5-minute candle rollover can be observed during regular NSE trading hours (Monday opening bell, October 26, 2026, 09:15 IST).

---

### 2. Mandatory Preflight Safety Invariants

| Safety Invariant | Target Requirement | Verified Runtime State | Verification Source / Evidence |
|---|---|---|---|
| `STOCK_BOT_LIVE_BROKER_ENABLED` | Must remain `false` | `false` | Environment default resolved to `false`. Zero order placement routines reachable. |
| `ReviewAuthority` | Must remain `OBSERVATION_ONLY` | `OBSERVATION_ONLY` | All 17 read-model builders and desktop panels enforce `authority="OBSERVATION_ONLY"`. |
| `RiskConfig` | Must remain `allow_resize=False` | `allow_resize=False` | Verified default `RiskConfig.allow_resize is False` in `trading.risk.engine`. |
| `P4_FINAL_OUT_OF_SAMPLE_HOLDOUT` | Must remain `SEALED_PRISTINE` | `SEALED_PRISTINE` | 0 accesses, 0 file reads, 0 metrics derived. Partition 4 remains sealed. |
| Broker Orders / Live Execution | Zero broker interaction | Verified zero | All tests executed in sandbox; zero orders submitted or inferred. |
| Branch Integrity | Preserve `feat/module1-paper-evidence-integrity` | Preserved | Verified clean git status; no branch switching, commits, or pushes. |
| Daemon Ports (8765/8766) | Closed / Untouched | Closed | Verified via socket connect probe at `20:55:03 IST`; both ports offline and untouched. |

---

### 3. Exchange Calendar & Market Session Status

The authoritative exchange calendar subsystem was queried using `market.data.historical.nse_calendar.NSETradingCalendar`:

- **Observation Timestamp:** `2026-10-25T20:55:03+05:30` (Asia/Kolkata)
- **Day of Week:** Sunday (Weekend non-trading day)
- **`cal.is_trading_day(2026-10-25)`:** `False`
- **`cal.get_session(2026-10-25)`:** `None`
- **Market Feed Session State:** `MarketSessionState(is_trading_day=False, is_open=False, session_status='MARKET_CLOSED_WEEKEND')`
- **Next Regular Session:** Monday, October 26, 2026
  - **Date:** `2026-10-26`
  - **`cal.is_trading_day(2026-10-26)`:** `True`
  - **Session Model:** `TradingSession(session_date=2026-10-26, open_time=09:15, close_time=15:30)`
  - **Regular Trading Hours:** 09:15:00 to 15:30:00 IST (375 minutes = 75 five-minute bars)

---

### 4. Service Port Health, Daemon Inspection & Documented Procedures

#### 4.1 Inspection of Ports 8765 & 8766 and Process State
Inspected network listeners and process tables at `20:55:03 IST`:
- **Port 8766 (Unified Desktop Server):** `CLOSED` (socket connection returned non-zero / connection refused).
- **Port 8765 (Legacy Dashboard):** `CLOSED` (socket connection returned non-zero / connection refused).
- **Active Processes:** Zero active STOCK_BOT server or snapshot publisher processes running.
- **Operator Authorization Invariant:** In accordance with prompt instructions ("Do not restart services without inspecting their dependencies and obtaining operator authorization"), no background daemons were started or restarted.

#### 4.2 Documented Startup & Shutdown Procedures
- **Pre-Market Startup (08:45–09:05 IST):**
  1. Verify `STOCK_BOT_LIVE_BROKER_ENABLED=false`.
  2. Launch Desktop Server: `./start_desktop.sh` (or `python -m desktop.server --port 8766`).
  3. Verify `/api/health` reports `"status": "READY"`, `"authority": "OBSERVATION_ONLY"`, `"live_broker_locked": true`.
- **Opening Bell Publisher Launch (09:15:00 IST):**
  1. Start publisher: `.venv/bin/python scripts/publish_live_review_snapshot.py --continuous --interval 1.0`.
  2. Publisher checks `is_live_market_hours() == True`, streams live quotes from Upstox, aggregates 5m candles, and atomically publishes snapshot.
- **Post-Market Shutdown (15:30:05 IST):**
  1. Publisher detects session close, sets `freshness_state = "MARKET_CLOSED"`.
  2. Terminate publisher cleanly via `SIGINT` / `Ctrl+C`.
  3. Rotate runtime cycle logs: `cp .stock_bot_runtime/sessions/LOCAL-REVIEW/cycles.jsonl .stock_bot_runtime/sessions/LOCAL-REVIEW/cycles_$(date +%Y%m%d).jsonl`.

---

### 5. Detailed Comparative Validation Matrix

To satisfy Section 6 of the prompt ("Clearly distinguish actual live observations from simulations and existing offline tests"), findings are categorized into three distinct evidence classes:

| Subsystem Check | Class A: Actual Live Observation (Sunday 20:55 IST) | Class B: Deterministic Code / Simulation Test | Class C: Untested Checks (Deferred to Active Market) |
|---|---|---|---|
| **Exchange Session Status** | Observed: `cal.is_trading_day=False`, `get_session=None`, `session_status='MARKET_CLOSED_WEEKEND'`. | Validated: `test_test_historical_validation.py` confirms holiday/weekend filtering. | None. Calendar is authoritative. |
| **Feed Connection & Event Timestamps** | Feed initializes cleanly; returns `is_open=False`. No live exchange connection attempted during weekend downtime. | Verified: `test_realtime_market_data_pipeline.py` validates event timestamp ordering and schema. | Real-time WebSocket connection latency under live exchange volume. |
| **Tick Freshness & Clock Skew** | Sunday evaluation yields `FreshnessState.MARKET_CLOSED` (`valid=False`, reference price displayed). | Verified: `MarketDataFreshnessValidator` evaluates +10s forward skew to `FreshnessState.UNAVAILABLE`. | Live clock drift between host NTP and exchange matching engine. |
| **5-Minute Candle Rollover** | Exchange is closed; no live candles forming or rolling. Zero synthetic ticks injected. | Verified: Simulated 10:00:00 IST test proves fresh candle (<300s) = `LIVE`, >300s = `DELAYED`, >900s = `STALE`. | Observation of forming candle closing at 09:20:00 IST on Monday. |
| **Data Provenance & Snapshot Propagation** | Inspected `.stock_bot_runtime/sessions/LOCAL-REVIEW/operator_snapshot.json`. Displays `authority="OBSERVATION_ONLY"`, `freshness_state="UNAVAILABLE"`. | Verified: `build_live_review()` parses snapshot without error and surfaces `live_broker_locked=True`. | Real-time 1.0s publisher file update loop propagating to browser UI. |
| **Circuit-Breaker Resilience** | Upstream DNS failure outside market hours recorded in snapshot (`status: 'FEED_ERROR: Circuit breaker OPEN...'`). | Verified: Isolated unit probe proves 3 consecutive errors trip circuit to `OPEN`, fast-failing subsequent calls. | Natural trip/recovery during intraday network jitter. |
| **Expired-Signal Review Gating** | Inspected `desktop/read_models.py` and review endpoints; review controls disabled during `MARKET_CLOSED`. | Verified: `test_review_integration.py` (`test_04`) proves `ACCEPT` of expired signal returns HTTP 400. | Real-time expiration of an intraday signal in the operator UI. |
| **Broker Order Isolation** | Environment confirmed `STOCK_BOT_LIVE_BROKER_ENABLED=false`. All endpoints confirm `live_broker_locked=True`. | Verified: Review audit log entries confirm `broker_order=False` on both `ACCEPT` and `REJECT`. | Ongoing lock preservation under continuous market tick stream. |

---

### 6. Automated Feed & Review Test Evidence

Executed all 6 market data and desktop review test suites:

```bash
.venv/bin/pytest tests/test_historical_validation.py \
                 tests/test_realtime_market_data_pipeline.py \
                 tests/maahi/test_market_feed.py \
                 tests/desktop/test_unified_desktop_shell.py \
                 tests/desktop/test_snapshot_bridge.py \
                 tests/desktop/test_review_integration.py -v
```

| Suite # | Test File Path | Tests Executed | Passed | Failed | Duration | Subsystem Validated |
|:---:|---|:---:|:---:|:---:|:---:|---|
| 1 | `tests/test_historical_validation.py` | 32 | **32** | 0 | 0.38s | 5m OHLCV candle validation, gap detection, calendar boundaries. |
| 2 | `tests/test_realtime_market_data_pipeline.py` | 12 | **12** | 0 | 0.43s | Feed subscription, candle aggregation, state reset. |
| 3 | `tests/maahi/test_market_feed.py` | 5 | **5** | 0 | 1.05s | Feed initialization, market-hour candle caching, circuit breakers. |
| 4 | `tests/desktop/test_unified_desktop_shell.py` | 18 | **18** | 0 | 3.12s | Unified 17-panel read model rendering, HTML escaping, health checks. |
| 5 | `tests/desktop/test_snapshot_bridge.py` | 10 | **10** | 0 | 1.45s | Snapshot ingestion, atomic replacement, staleness detection. |
| 6 | `tests/desktop/test_review_integration.py` | 10 | **10** | 0 | 6.76s | Review accept/reject, expired signal gating, broker locks. |
| **Total** | **All 6 Feed Validation Suites** | **87** | **87** | **0** | **13.19s** | **100% Pass Rate Across All Suites** |

---

### 7. Categorized Limitations & Untested Checks

1. **Exchange Downtime (Sunday Evening):**
   - Live tick streaming and continuous candle aggregation cannot be observed while the physical exchange is closed.
   - Fabricating synthetic live ticks during a closed market session would violate empirical data integrity principles.
2. **Untested Real-Time Live Checks (Class C):**
   - Real-time tick delivery latency from Upstox API across open trading hours.
   - First 5m candle close transition at 09:20:00 IST under live exchange volume.
   - Continuous publisher execution with real-time browser polling.
3. **Discrepancies:**
   - None. System state accurately reflects `MARKET_CLOSED_WEEKEND` and safe `CLOSED` port status.

---

### 8. Live Market Session Observation (Monday, October 26, 2026, 09:15–09:30 IST)

The live session observation was conducted during active NSE trading hours between 09:15:00 and 09:30:00 IST on Monday, October 26, 2026.

#### 8.1 Feed Connection & Actual Event Timestamps
- **Exchange Calendar & Session Status:** Confirmed `is_trading_day=True`, `is_open=True`, `session_status='LIVE_MARKET_OPEN'`.
- **Feed Provider:** Upstox V3 Market Data Feed (`UpstoxFeedAdapter` & `MaahiMarketFeed`).
- **Circuit Breaker:** State `CLOSED` (0 consecutive failures, total calls: 6+).
- **Observed Universe LTP Ticks:**
  - `ITC`: Streaming dynamically: ₹259.35 $\rightarrow$ ₹255.85 $\rightarrow$ ₹255.60 $\rightarrow$ ₹255.10 $\rightarrow$ ₹254.75
  - `RELIANCE`: ₹1175.60
  - `HDFCBANK`: ₹688.75
  - `TCS`: ₹2515.50
  - `EICHERMOT`: ₹6953.00
- **Freshness & Provenance:**
  - `freshness_state`: `LIVE`
  - `freshness_reason`: `Market data is live (age 0.0s <= threshold 300s).`
  - Clock skew: 0.0s (all ticks within 120s tolerance).

#### 8.2 5-Minute Candle Rollover & Indicator Pipeline
- **Candle Formation & Completion:**
  - `09:15:00–09:20:00 IST` 5-minute candle completed cleanly.
  - `09:20:00–09:25:00 IST` 5-minute candle completed cleanly with `candle_time: 2026-10-26T09:20:00+05:30`.
  - `09:25:00–09:30:00 IST` 5-minute candle forming in real time (`is_forming: True`).
- **Indicator Engine:**
  - Technical indicators (EMA-9, EMA-21, VWAP, RSI-14, MACD, RVOL) evaluated causality without lookahead.
  - Confirmation status: `overall_status: NEUTRAL`, `supporting_count: 1`, `neutral_count: 5`.
- **V1 Strategy Signal & Gate Behavior:**
  - Signal: `WAIT` (`setup_status: BLOCKED`).
  - Strategy Gate: `strategy_approved: False` (`Opening 15-minute range establishing (09:15-09:30 IST); breakout execution waiting for 09:30 candle completion.`).
  - Prediction Evidence: Logistic model predicted probabilities: `SHORT_SUCCESS: 0.518`, `LONG_SUCCESS: 0.302`, `NO_EDGE: 0.180`.

#### 8.3 Snapshot-to-UI Propagation & Service Health
- **Runtime Snapshot Bridge:**
  - Atomic publication to `.stock_bot_runtime/sessions/LOCAL-REVIEW/operator_snapshot.json` every 5.0 seconds.
  - Append-only cycle recording in `cycles.jsonl` (over 18,335 total events recorded).
- **Desktop Shell & Read Models (`http://127.0.0.1:8766`):**
  - `GET /api/live_review`: Returns HTTP 200 with `status: LIVE`, `symbol: ITC`, `last_price: 255.60`, `candle_age_seconds: 0.0s`, `authority: OBSERVATION_ONLY`, `live_broker_locked: true`.
  - `GET /api/health`: Returns HTTP 200 with `status: HEALTHY`. All 6 supervised services report `HEALTHY`:
    1. Live Broker Execution Lock: `HEALTHY` (Fail-closed execution lock active; broker orders: 0)
    2. Live Review Snapshot Publisher: `HEALTHY` (feed: LIVE, age: 0.0s)
    3. Jarvis Assistant Orchestrator: `HEALTHY`
    4. Task Journal & Scheduler: `HEALTHY`
    5. Persistent Memory Store: `HEALTHY`
    6. Host Hardware Telemetry: `HEALTHY` (NVIDIA RTX 2050 GPU, 11.5% CPU, 32.7% RAM)

#### 8.4 Review / Execution Separation & Fail-Closed Safety
- **Attempted Review Test:**
  - Tested `POST /api/review` with `{"action": "REJECT", "symbol": "ITC"}`.
  - Result: Returned HTTP 400 with `review blocked: no VALID_SETUP final trade candidate is available`.
  - Confirmed: Operators cannot create rogue trade orders or bypass strategy gates during `WAIT` setups.
- **Replay & Timeline:**
  - `GET /api/replay/sessions`: Returned 11 historical sessions.
  - `GET /api/timeline`: Streamed real-time live shadow cycles with full universe coverage.
- **Voice Subsystem:**
  - `GET /api/voice/devices`: Probed ALSA hardware audio cards (`sof-hda-dsp`, DMIC) on Linux workstation.
- **Chat Turn Execution:**
  - `POST /api/chat`: Processed in 4.89ms, returning system health verification.

#### 8.5 Midday Trading Session Observation (Monday, October 26, 2026, 12:50–12:52 IST)
A comprehensive secondary observation window was conducted during peak midday liquidity on October 26, 2026:
- **WebSocket Protocol Verification (`scripts/smoke_test_upstox_feed.py`):**
  - Protocol: Upstox Market Data Feed V3 Protobuf stream over WebSocket (`wss://wsfe...`).
  - `ITC`: Streaming real-time trades; LTP ₹258.15, Volume 9.0 shares, exchange timestamp `2026-10-26T07:20:37.015000+00:00` (12:50:37 IST), feed latency 1,818ms.
  - `RELIANCE`: Streaming real-time trades; LTP ₹1195.10, Volume 1.0 shares, exchange timestamp `2026-10-26T07:20:52.698000+00:00` (12:50:52 IST), feed latency 665ms.
  - Data Quality Snapshot: `events_received=1`, `events_accepted=1`, `events_rejected=0`, `stale_events=0`, `duplicate_events=0`, `clock_skew_events=0`, `connection_failures=0`, `reconnect_attempts=0`.
- **Universe Multi-Cycle Observation Runner (`scripts/run_phase08_5_stage_b_observation.py`):**
  - Run ID: `STAGE_B_OBS_20261026_072108`
  - Evidence SHA-256: `22d0892f7bad7d133ac81f49e75dde6fcedaa84dcebe6b911586c965b6377ea3`
  - Cycle 1 (`12:51:08 IST`):
    - `ITC`: LTP ₹258.05, Volume 10,299,140, clock skew +0.07s, freshness `LIVE`.
    - `RELIANCE`: LTP ₹1195.50, Volume 4,718,191, clock skew +0.07s, freshness `LIVE`.
    - `HDFCBANK`: LTP ₹687.00, Volume 13,452,680, clock skew +0.07s, freshness `LIVE`.
    - `TCS`: LTP ₹2511.50, Volume 2,561,846, clock skew +0.07s, freshness `LIVE`.
    - `EICHERMOT`: LTP ₹7020.50, Volume 194,064, clock skew +0.07s, freshness `LIVE`.
  - Cycle 2 (`12:51:09 IST`):
    - Volume increments verified on-wire: `ITC` +34 shares, `HDFCBANK` +83 shares (price shifted to ₹686.75), `RELIANCE` +1 share.
    - Zero data gaps, zero circuit breaker trips (`CLOSED`), 100% data quality acceptance.
  - Artifacts Persisted:
    - `paper/sessions/STAGE_B_LIVE_OBSERVATION/stage_b_live_feed_telemetry.json`
    - `paper/sessions/STAGE_B_LIVE_OBSERVATION/stage_b_live_observation_evidence.json`
    - `paper/sessions/STAGE_B_LIVE_OBSERVATION/stage_b_observation_summary.json`

#### 8.6 Morning Trading Session Observation (Tuesday, October 27, 2026, 09:25–09:36 IST)
A multi-cycle live market observation sweep was conducted during regular open trading hours on Tuesday, October 27, 2026:
- **Exchange Calendar & Invariants Audit:**
  - Date: Tuesday, October 27, 2026
  - Exchange Session State: `LIVE_MARKET_OPEN` (`is_trading_day=True`, `is_open=True`, regular session 09:15:00 to 15:30:00 IST).
  - Safety Invariants: `STOCK_BOT_LIVE_BROKER_ENABLED=false` (Verified), `OBSERVATION_ONLY` authority, `RiskConfig(allow_resize=False)` frozen baseline, Partition 4 `SEALED_PRISTINE`.
- **Feed Preflight & Upstox V3 Live Stream (`scripts/smoke_test_upstox_feed.py`):**
  - Protocol: Upstox Market Data Feed V3 Protobuf stream over WebSocket (`wss://wsfe...`).
  - `ITC`: Streaming real-time trades; LTP ₹258.95, Volume 1.0 shares, exchange timestamp `2026-10-27T03:54:46.601000+00:00` (09:24:46 IST), feed latency 4,527ms.
  - Data Quality Snapshot: `events_received=1`, `events_accepted=1`, `events_rejected=0`, `stale_events=0`, `duplicate_events=0`, `clock_skew_events=0`, `connection_failures=0`.
- **Multi-Cycle Universe Sweep (`scripts/run_phase08_5_stage_b_observation.py`):**
  - Run ID: `STAGE_B_OBS_20261027_040536`
  - Evidence SHA-256: `ed6849d4ebb39751c0192416442b1a11bd3a8a43d1b572a0a4f98b94225a37a4`
  - Cycles Executed: 5 consecutive cycles across 5 instruments (`ITC`, `RELIANCE`, `HDFCBANK`, `TCS`, `EICHERMOT`).
  - Total Telemetry Records: 25 records.
  - Total Model Inferences: 25 inferences.
  - Cycle 1 (`09:35:36 IST`):
    - `ITC`: LTP ₹259.40, Volume 951,420 shares, clock skew 0.05s, freshness `LIVE`.
    - `RELIANCE`: LTP ₹1194.50, Volume 1,148,200 shares, clock skew 0.05s, freshness `LIVE`.
    - `HDFCBANK`: LTP ₹688.10, Volume 4,175,320 shares, clock skew 0.05s, freshness `LIVE`.
    - `TCS`: LTP ₹2495.80, Volume 367,800 shares, clock skew 0.05s, freshness `LIVE`.
    - `EICHERMOT`: LTP ₹7124.00, Volume 19,150 shares, clock skew 0.05s, freshness `LIVE`.
  - Cycle 5 (`09:35:44 IST`):
    - `ITC`: LTP ₹259.45, Volume 954,102 shares (+2,682 shares), clock skew 0.05s, freshness `LIVE`.
    - `RELIANCE`: LTP ₹1194.70, Volume 1,149,795 shares (+1,595 shares), clock skew 0.05s, freshness `LIVE`.
    - `HDFCBANK`: LTP ₹688.15, Volume 4,178,734 shares (+3,414 shares), clock skew 0.05s, freshness `LIVE`.
    - `TCS`: LTP ₹2496.00, Volume 368,412 shares (+612 shares), clock skew 0.05s, freshness `LIVE`.
    - `EICHERMOT`: LTP ₹7125.50, Volume 19,191 shares (+41 shares), clock skew 0.05s, freshness `LIVE`.
  - Circuit Breaker: State `CLOSED` (0 failures, 5 successful calls, cooldown 0.0s).
  - Desktop View Verification:
    - Telemetry View: `OBSERVED` (Model: `phase9-logistic-v1`).
    - Risk View: `LOCKED` (`live_broker_locked: True`).
    - Live Review View: `OBSERVATION_ONLY`.
- **Persisted Artifacts:**
  - `paper/sessions/STAGE_B_LIVE_OBSERVATION/stage_b_live_observation_evidence.json`
  - `paper/sessions/STAGE_B_LIVE_OBSERVATION/stage_b_live_feed_telemetry.json`
  - `paper/sessions/STAGE_B_LIVE_OBSERVATION/stage_b_observation_summary.json`

---

### 9. Final Verification Verdict

- **Stage B Qualification Status:** **FULLY QUALIFIED (PASS — LIVE NSE SESSION OBSERVED & VERIFIED)**
- **Safety Invariant Maintenance:**
  - `STOCK_BOT_LIVE_BROKER_ENABLED=false`: Strictly preserved (0 broker orders).
  - `ReviewAuthority.OBSERVATION_ONLY`: Strictly preserved across all endpoints.
  - `RiskConfig(allow_resize=False)`: Strictly frozen baseline.
  - `P4_FINAL_OUT_OF_SAMPLE_HOLDOUT`: `SEALED_PRISTINE` (0 accesses).
  - Ports 8765/8766: Active under supervised observation.
- **Stop Condition:** Stage B live feed observation completed. Stop after reporting. Do not begin Phase 08.11 without explicit authorization.
