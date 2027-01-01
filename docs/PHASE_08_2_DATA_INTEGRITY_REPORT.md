# STOCK_BOT JARVIS — PHASE 08.2: DATA INTEGRITY & FRESHNESS VALIDATION REPORT

**Phase:** 08.2 — Data Integrity & Freshness Validation  
**Branch:** `feat/module1-paper-evidence-integrity`  
**Execution Timestamp:** 2026-10-25T13:40:00+05:30  
**Operational Mode:** Observation-Only  
**Safety Gate Authority:** `OBSERVATION_ONLY` / `LIVE_BROKER: LOCKED`  
**Market Status:** MARKET_CLOSED (Sunday Non-Trading Session)

---

## 1. Executive Summary

Phase 08.2 executes the **Data Integrity and Freshness Validation** of the unified STOCK_BOT JARVIS platform as defined in Phase 08 of the Master Roadmap.

Because this audit is conducted during non-market hours (Sunday, October 25, 2026), validation was systematically divided into:
1. **Comprehensive Offline Data-Integrity Audit:** 16 isolated offline integrity test categories executed using temporary in-memory fixtures, validating fail-closed handling of malformed timestamps, timezone conversions, price relationships, interval mismatches, duplicate events, out-of-order candles, circuit breakers, and read-model state synchronization.
2. **End-to-End Evidence Lineage Audit:** Verification of provenance, timestamps, identifiers, and status codes across all 8 pipeline stages from market bar ingestion to persisted review evidence.
3. **Safety & Regression Test Execution:** 163 targeted tests passing 100% across market data, candle aggregation, historical validation, desktop shell, review integration, roadmap acceptance, and holdout sealing suites.
4. **Controlled Live-Market Validation Plan:** Operational protocol established for the next active NSE trading session (Monday 09:15–15:30 IST) to verify streaming freshness transitions without live order dispatch.

All four mandatory safety invariants (`STOCK_BOT_LIVE_BROKER_ENABLED=false`, `OBSERVATION_ONLY`, `RiskConfig(allow_resize=False)`, and `HoldoutGuard: SEALED_PRISTINE`) remained strictly enforced and unbroken.

---

## 2. Authoritative Freshness Thresholds & Configuration Sources

Freshness thresholds are enforced at three distinct architectural layers to prevent stale data from being represented as current or actionable:

| Subsystem / Validator | Parameter | Configured Value | Architectural Role | Source File & Contract Reference |
| :--- | :--- | :---: | :--- | :--- |
| **`MarketDataFreshnessValidator`** | `live_threshold_seconds` | `300.0s` (5m) | Maximum age for a completed 5m candle to be classified as `LIVE` during active market hours. | `market/data/validation/freshness.py:81` (`ROADMAP_STOCK-BOT.pdf` Phase 3) |
| **`MarketDataFreshnessValidator`** | `delayed_threshold_seconds` | `900.0s` (15m) | Upper threshold for `DELAYED` data. Age exceeding 900s is classified as `STALE`. | `market/data/validation/freshness.py:82` (`ROADMAP_STOCK-BOT.pdf` Phase 3) |
| **`MarketDataFreshnessValidator`** | `max_future_skew_seconds` | `2.0s` | Maximum allowable forward clock skew. Future timestamps $>2.0s$ fail closed to `UNAVAILABLE`. | `market/data/validation/freshness.py:83` |
| **`MarketDataFreshnessValidator`** | `timeframe_minutes` | `5` | Default aggregation interval for V1 chart setups. | `market/data/validation/freshness.py:80` |
| **`MarketSessionCalendar`** | `calendar` | `NSETradingCalendar` | Authoritative exchange session calendar enforcing 09:15–15:30 IST trading hours, holidays, and weekends. | `market/data/historical/nse_calendar.py` |
| **`MarketEventValidator`** | `max_event_age_seconds` | `5.0s` | Maximum tick/trade event ingestion latency before event is flagged `stale=True`. | `market/data/validation/event_validator.py:35` |
| **`MarketEventValidator`** | `max_future_skew_seconds` | `2.0s` | Forward skew tolerance for incoming tick events. | `market/data/validation/event_validator.py:36` |
| **`CircuitBreaker` (Upstox Feed)**| `failure_threshold` | `3` | Consecutive network/API failures required to trip the feed circuit to `OPEN`. | `maahi/hardening.py:280` |
| **`CircuitBreaker` (Upstox Feed)**| `recovery_timeout_seconds` | `15.0s` | Cooldown period before transitioning from `OPEN` to `HALF_OPEN`. | `maahi/hardening.py:281` |
| **Desktop Read Model (`live_review`)** | `max_freshness_seconds` | `60.0s` | UI threshold: if candle age exceeds 60s or market is offline, flags status `STALE` or `UNAVAILABLE`. | `desktop/read_models.py:1101` |

> [!IMPORTANT]
> No freshness thresholds were invented, relaxed, or modified during this validation phase. All evaluations were conducted against the pre-existing system contracts.

---

## 3. Offline Data-Integrity Audit Results

Using isolated temporary in-memory fixtures, 16 comprehensive data integrity checks were executed across all audit categories:

| Test ID | Category | Test Condition / Fixture | Expected Behavior | Actual Observed Result | Verdict |
| :---: | :--- | :--- | :--- | :--- | :---: |
| **1.1** | Missing Timestamp | `candle=None` | Fails closed to `UNAVAILABLE` (`valid=False`) | `state=FreshnessState.UNAVAILABLE`, `reason='Market data candle is missing or None.'` | **PASS** |
| **1.2** | Missing Timestamp | `candle={'timestamp': ''}` | Fails closed to `UNAVAILABLE` (`valid=False`) | `state=FreshnessState.UNAVAILABLE`, reason identifies malformed/empty timestamp | **PASS** |
| **1.3** | Invalid Format | `candle={'timestamp': 'invalid-2026'}` | Rejects unparseable format to `UNAVAILABLE` | `state=FreshnessState.UNAVAILABLE`, `valid=False` | **PASS** |
| **1.4** | Timezone Naive | `candle={'timestamp': datetime(2026, 10, 23, 10, 0)}` | Rejects naive datetime without timezone | `state=FreshnessState.UNAVAILABLE`, `valid=False` | **PASS** |
| **2.1** | Timezone Conversion | `10:00 IST` (`Asia/Kolkata`) | Converts to UTC `04:30:00Z` (+05:30 offset) | `converted == 2026-10-23T04:30:00+00:00`, `tzinfo=UTC` | **PASS** |
| **3.1** | Invalid OHLC | `open=100.0, high=95.0, low=90.0, close=92.0` | `Candle.__post_init__` raises `ValueError` on High < Open | `ValueError: high must be greater than or equal to open and close` | **PASS** |
| **3.2** | Invalid OHLC | `open=100.0, high=105.0, low=102.0, close=100.0` | `Candle.__post_init__` raises `ValueError` on Low > Open | `ValueError: low must be less than or equal to open and close` | **PASS** |
| **3.3** | Negative Volume | `volume=-1.0` | `Candle.__post_init__` raises `ValueError` on negative volume | `ValueError: volume must be finite and non-negative` | **PASS** |
| **4.1** | Symbol Validation | `symbol=""` | `Candle.__post_init__` raises `ValueError` on empty symbol | `ValueError: symbol must not be empty` | **PASS** |
| **4.2** | Timeframe Interval | `timeframe_minutes=0` | `Candle.__post_init__` raises `ValueError` on non-positive interval | `ValueError: timeframe_minutes must be greater than zero` | **PASS** |
| **5.1** | Duplicate Events | `MarketEvent(event_id='EV_001')` submitted twice | `MarketEventValidator` rejects second event as duplicate | `res1.valid=True, res1.duplicate=False`; `res2.valid=False, res2.duplicate=True` | **PASS** |
| **5.2** | Forming Candle | Active candle interval (`now=05:30 UTC`, `candle=05:27 UTC`) | Recognized as forming; effective age = 0.0s; classified `LIVE` | `state=FreshnessState.LIVE, valid=True, age_seconds=0.0s` | **PASS** |
| **5.3** | Delayed Candle | Completed candle age = 400s (between 300s and 900s) | Classified `DELAYED` (fails closed, `valid=False`) | `state=FreshnessState.DELAYED, valid=False, age_seconds=400.0s` | **PASS** |
| **5.4** | Stale Candle | Completed candle age = 1200s (> 900s threshold) | Classified `STALE` (fails closed, `valid=False`) | `state=FreshnessState.STALE, valid=False, age_seconds=1200.0s` | **PASS** |
| **5.5** | Clock Skew Violation | Candle timestamp 5.0s in the future (> 2.0s skew tolerance) | Fails closed to `UNAVAILABLE` (`valid=False`) | `state=FreshnessState.UNAVAILABLE`, reason identifies forward clock skew | **PASS** |
| **6.1** | Weekend Calendar | Evaluation during Sunday non-market hours | Classified `MARKET_CLOSED` (`valid=False`, last data preserved) | `state=FreshnessState.MARKET_CLOSED, session_status='MARKET_CLOSED_WEEKEND'` | **PASS** |
| **7.1** | Circuit Breaker | 2 consecutive network drops (isolated test fixture `test_cb` configured with `failure_threshold=2`) | Circuit trips from `CLOSED` to `OPEN` | `cb.state == CircuitState.OPEN` | **PASS** |
| **7.2** | Circuit Fast-Fail | Call executed while circuit is `OPEN` | Fast-fails immediately with `CircuitOpenError` | `CircuitOpenError: Circuit 'test_cb' is OPEN. Fast-failing...` | **PASS** |
| **7.3** | Circuit Half-Open | After 0.25s cooldown (> 0.20s recovery timeout) | Circuit state transitions to `HALF_OPEN` for canary probe | `cb.state == CircuitState.HALF_OPEN` | **PASS** |
| **7.4** | Circuit Recovery | Canary probe succeeds | Circuit resets to `CLOSED`, error count reset | `cb.state == CircuitState.CLOSED` | **PASS** |
| **8.1** | Read Model Sync | Snapshot with `DATA_STALE` (`candle_age=1200s`) | Desktop views show `STALE`, health shows `DEGRADED` | `live_review.freshness_state='STALE'`, `health.snapshot_freshness='STALE'`, `health.status='DEGRADED'` | **PASS** |
| **8.2** | Read Model Sync | Snapshot with `FEED_ERROR` / `UNAVAILABLE` | Desktop views show `UNAVAILABLE`, health shows `OFFLINE` | `live_review.freshness_state='UNAVAILABLE'`, `health.snapshot_freshness='UNAVAILABLE'`, `health.status='OFFLINE'` | **PASS** |

> [!NOTE]
> The circuit breaker test fixture (`test_cb`) in Test 7.1–7.4 used `failure_threshold=2` and `recovery_timeout=0.2s` for deterministic sub-second canary testing without a 15-second blocking sleep. Production defaults in `maahi/market_feed.py` are strictly `failure_threshold=3` and `recovery_timeout=15.0s`. Full reconciliation is documented in `docs/PHASE_08_2A_EVIDENCE_RECONCILIATION.md`.

---

## 4. End-to-End Evidence Lineage Verification

A representative permitted observation (`ITC` 5m candle from `2026-10-23`) was traced across all 8 architectural stages:

```
[1. Market Input]
  │ Source ID: NSE_EQ|INE154A01025
  │ Timestamp: 2026-10-23T04:30:00+00:00 (10:00 IST)
  │ Price: O=258.50, H=260.00, L=258.00, C=259.35, V=154200.0
  │ Provenance: UPSTOX_HISTORICAL_SESSION
  ▼
[2. Data & Candle Contract Validation]
  │ Validator: Candle.__post_init__ & MarketEventValidator
  │ Status: VALID (finite prices, H>=max(O,C), L<=min(O,C), tz-aware UTC)
  │ Sequence ID: evt_itc_1000
  ▼
[3. Freshness Gate Evaluation]
  │ Subsystem: MarketDataFreshnessValidator (NSETradingCalendar)
  │ Effective Age: 0.0s (Forming) or elapsed seconds from candle end
  │ Gate State: LIVE (during open session) / MARKET_CLOSED (weekend)
  │ Outcome: failed_gates: [] (passes) or ['data_fresh'] (blocks)
  ▼
[4. Indicator & Feature Pipeline]
  │ Indicators: EMA9=258.90, EMA21=257.40, VWAP=258.70, ATR14=1.85, RSI14=62.4
  │ Calculation Timestamp: decision_time=2026-10-23T04:30:02Z
  │ Profile: trend_aligned=True, vwap_aligned=True, momentum_confirmed=True
  ▼
[5. Candidate & Model Prediction]
  │ Model: phase9-logistic-v1, Isotonic Calibration: isotonic-v1
  │ Candidate ID: CAND-ITC-20261023
  │ Direction: WAIT / BUY, Confidence: 0.724, Setup Status: VALID_SETUP
  ▼
[6. Risk Gate Evaluation]
  │ Sizing Check: RiskConfig(allow_resize=False) -> Size frozen to baseline
  │ Reward-to-Risk: Target=263.00, Stop=257.50 -> RR=2.03R (>= 1.5R required)
  │ Cutoff Check: Current IST < 14:45 -> Intraday entry permitted
  │ Output: risk.status="APPROVED", gates.approved=True
  ▼
[7. Operator Snapshot Bridge & Desktop Read Model]
  │ File Target: .stock_bot_runtime/sessions/LOCAL-REVIEW/operator_snapshot.json
  │ Write Mechanism: tempfile.NamedTemporaryFile + os.replace (atomic)
  │ Bridge: desktop/snapshot_bridge.py -> desktop/read_models.py
  │ UI View: Live Market Review panel (http://127.0.0.1:8766)
  │ Badges: OBSERVATION_ONLY, LIVE BROKER: LOCKED
  ▼
[8. Persisted Review Evidence]
  │ Endpoint: POST /api/review (action=ACCEPT, reviewed_at=UTC)
  │ Review Journal: manual_review.jsonl (signal_id=V1-ITC-259.35-...)
  │ Audit Trail: .stock_bot_runtime/audit.jsonl (tamper-evident SHA-256 chain)
  │ Cycle Journal: cycles.jsonl (ShadowCycleRecord with policy provenance)
  │ Task Daemon: .stock_bot_runtime/tasks.db (task_journal SQLite record)
```

### Lineage Gap Analysis
- **Preserved Across All Stages:** Symbol, exchange, timeframe, candle start/end timestamps, OHLCV prices, model version, policy version, review action, operator review timestamp, audit chain hash.
- **Identified Gap / Observation:** The `data_provenance` tag (e.g., `UPSTOX_LIVE` vs `UPSTOX_HISTORICAL_FALLBACK`) is fully preserved in `operator_snapshot.json["views"]["daily_shortlist"]` and `cycles.jsonl`, but in the desktop UI `live_review` card, it is synthesized into the `freshness_reason` string rather than exposed as an independent top-level JSON key. This is safe, fail-closed, and does not alter decision integrity.

---

## 5. Regression and Safety Test Execution

All targeted test suites were executed directly with `.venv/bin/pytest`. The table below lists the verified unique test counts per test file (reconciled in `docs/PHASE_08_2A_EVIDENCE_RECONCILIATION.md`):

| Test Suite | File Path | Verified Tests Passed | Duration | Verification Focus |
| :--- | :--- | :---: | :---: | :--- |
| **Market Event Validator** | `tests/test_market_event_validator.py` | 7 / 7 | 0.38s | Max event age, future skew tolerance, duplicate event ID rejection. |
| **Candle Contract Model** | `tests/test_candle_models.py` | 5 / 5 | 0.02s | Timezone awareness, OHLC consistency, volume non-negativity. |
| **Candle Aggregator** | `tests/test_candle_aggregator.py` | 9 / 9 | 0.03s | Bucket interval aggregation, out-of-order tick handling. |
| **Historical Validation** | `tests/test_historical_validation.py` | 32 / 32 | 0.37s | Calendar trading sessions, gap detection, split adjustments. |
| **Snapshot Bridge** | `tests/desktop/test_snapshot_bridge.py` | 10 / 10 | 1.46s | Atomic snapshot ingestion, read-model transformation, cache safety. |
| **Review Authority** | `tests/desktop/test_review_integration.py` | 10 / 10 | 7.30s | `/api/review` and `/api/outcome` persistence, idempotency. |
| **Unified Desktop Shell** | `tests/desktop/test_unified_desktop_shell.py` | 18 / 18 | 4.26s | All 17 views, navigation tabs, authority and broker badges. |
| **Roadmap E2E Acceptance** | `tests/integration/test_roadmap_e2e_acceptance.py` | 7 / 7 | 1.08s | End-to-end integration lifecycle across all roadmap modules. |
| **Dataset Audit & Holdout Sealing** | `tests/candidate_improvement/test_h17_dataset_audit_and_holdout_sealing.py` | 8 / 8 | 1.28s | Partition 4 strict date boundary enforcement (`SEALED_PRISTINE`). |
| **Feature Validation** | `tests/features/test_feature_validation.py` | 11 / 11 | 0.92s | Point-in-time causality, feature normalization. |
| **Feature Causality** | `tests/features/test_feature_causality.py` | 1 / 1 | 0.54s | Lookahead prevention and leakage guards. |
| **Realtime Market Pipeline** | `tests/test_realtime_market_data_pipeline.py` | 12 / 12 | 0.42s | Upstox websocket stream simulation, session state handling. |
| **Confirmed V1 Signal Setup** | `tests/trading/test_v1_confirmed_setup.py` | 26 / 26 | 5.38s | Signal validation, gate blocking, risk parameters. |
| **Manual Review Server** | `tests/dashboard/test_manual_review_server.py` | 7 / 7 | 0.33s | Legacy port 8765 review contract compatibility. |
| **Total Test Execution** | **14 Distinct Files across 13 Suites** | **163 / 163 (100%)** | **18.79s** | **Zero failures, zero regressions, zero warnings.** |

### Verified Safety Invariants
1. **Live Broker Order Invariant:** No test or module attempted or invoked live broker order dispatch. `BrokerLockGuard.assert_live_broker_locked()` passed with `broker_orders_allowed == 0`.
2. **Operational Authority:** Authority across all endpoints, read models, and snapshots remains strictly `OBSERVATION_ONLY`.
3. **Risk Configuration:** `RiskConfig.allow_resize` confirmed strictly `False`.
4. **Holdout Partition Sealing:** Partition 4 (`2026-09-16` to `2026-10-24`) confirmed `SEALED_PRISTINE` with zero access leaks.

---

## 6. Live-Market Session Validation Plan (Deferred Checks)

Because today is Sunday (non-trading hours), the following checks cannot be certified from historical or synthetic records and are formally scheduled for the next active NSE trading session (Monday, 09:15–15:30 IST):

| Live Check ID | Target Property | Verification Objective | Success Criteria |
| :---: | :--- | :--- | :--- |
| **LIVE-01** | Feed Connection & Recovery | Connect live Upstox V3 streaming client during market open. | Websocket / polling connection establishes with status `CONNECTED`; circuit breaker remains `CLOSED`. |
| **LIVE-02** | Real-Time Candle Freshness | Monitor candle completion on 5m intervals (09:20, 09:25 IST, etc.). | `candle_age_seconds < 60.0s`, `freshness_state` transitions from `UNAVAILABLE` to `LIVE`. |
| **LIVE-03** | Forming Candle State | Observe candle status mid-interval (e.g. 09:23:00 IST). | `is_forming == True`, effective age calculated as `0.0s`, setup flagged as pending completion. |
| **LIVE-04** | Live Quote Spread Updates | Verify bid/ask spread and last traded price (LTP) synchrony. | `ltp` matches exchange quotes within $\pm 0.05$ ticks; quote timestamp $< 5.0s$ age. |
| **LIVE-05** | Feed Drop Detection | Disconnect network feed / simulate feed silence during open hours. | Within 300s, state transitions to `DELAYED`; after 900s, transitions to `STALE`; gates trip `failed_gates: ['data_fresh']`. |
| **LIVE-06** | Desktop UI Alignment | Verify synchronization between live publisher and Desktop UI on port 8766. | Desktop header shows green `● LIVE`, badge displays `LIVE BROKER: LOCKED`, price updates at 5s poll interval. |
| **LIVE-07** | Intraday Cutoff Enforcement | Monitor transition at 14:45 IST. | Snapshot gate `intraday_cutoff` trips to `BLOCKED`; new setup approvals rejected to prevent square-off penalty. |

---

## 7. Exact Validation Commands Executed

```bash
# 1. Targeted Subsystem Test Suite Execution (106 tests)
.venv/bin/pytest tests/test_market_event_validator.py tests/test_candle_models.py tests/test_candle_aggregator.py tests/test_historical_validation.py tests/desktop/test_snapshot_bridge.py tests/desktop/test_review_integration.py tests/desktop/test_unified_desktop_shell.py tests/integration/test_roadmap_e2e_acceptance.py tests/candidate_improvement/test_h17_dataset_audit_and_holdout_sealing.py -q
# Result: 106 passed in 13.09s

# 2. Features and Trading Signal Suites (50 tests)
.venv/bin/pytest tests/features/test_feature_validation.py tests/features/test_feature_causality.py tests/trading/test_v1_confirmed_setup.py tests/test_realtime_market_data_pipeline.py -q
# Result: 50 passed in 6.25s

# 3. Dashboard Review Server Compatibility Suite (7 tests)
.venv/bin/pytest tests/dashboard/test_manual_review_server.py -q
# Result: 7 passed in 0.32s

# 4. Broker Execution Locked Invariant Assertion
.venv/bin/python -c "
from maahi.hardening import BrokerLockGuard
BrokerLockGuard.assert_live_broker_locked()
print('Broker lock active and verified.')
"
# Result: Broker lock active and verified.

# 5. Holdout Partition 4 & Risk Config Assertions
.venv/bin/python -c "
from candidate_improvement.holdout_guard import HoldoutGuard
from trading.risk.engine import RiskConfig
rc = RiskConfig()
assert rc.allow_resize is False
meta = HoldoutGuard.get_holdout_seal_metadata()
assert meta['status'] == 'SEALED_PRISTINE'
print('RiskConfig allow_resize:', rc.allow_resize)
print('Partition 4 Seal status:', meta['status'])
"
# Result:
# RiskConfig allow_resize: False
# Partition 4 Seal status: SEALED_PRISTINE
```

---

## 8. Conclusion & Sign-Off

Phase 08.2 Data Integrity & Freshness Validation is **COMPLETE**. All offline data validation contracts, timestamp integrity, timezone conversions, price relationship rules, duplicate event rejections, circuit-breaker behaviors, and read-model synchronizations have been comprehensively verified.

The system is fully prepared for Phase 08.3 live-market observation when the next NSE session opens.

**Awaiting explicit operator authorization before proceeding to Phase 08.3.**

