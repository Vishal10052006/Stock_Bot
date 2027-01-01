# STOCK_BOT — TRADE SETUP OUTCOME DETECTION ENGINE REPORT
## Production Architecture, Independent Price-Event Monitoring & Post-Breach Empirical Intelligence

**Date:** 2026-11-12  
**System:** STOCK_BOT  
**Repository:** Vishal10052006/Stock_Bot  
**Governance Invariant:** `LIVE BROKER: LOCKED` (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)  
**Separation Invariant:** Unexecuted algorithmic recommendations are strictly separated from actual financial trades (`is_realized_financial_loss=False`, Capital Loss = ₹0.00).

---

## 1. Executive Summary & Objective

The **Trade Setup Outcome Detection Engine** is an independent, production-grade subsystem that continuously tracks previously generated trade recommendations across the entire monitored universe, automatically detecting when any setup reaches its original Stop Loss or Targets without requiring manual intervention.

### Core Architectural Invariants:
1. **Separation of Recommendation State vs. Actual Trade State:**
   - **Recommendation State Machine:** `ACTIVE` → `TARGET 1 HIT` / `TARGET 2 HIT` / `TARGET 3 HIT` / `SL BREACHED` / `INVALIDATED` / `EXPIRED`.
   - **Actual Trade State Machine (User Executed):** `ACCEPTED` → `OPEN` → `PARTIALLY_CLOSED` → `CLOSED`.
   - An unexecuted recommendation that breaches its Stop Loss is classified as an algorithmic `SL_BREACHED` event triggering strategic diagnostics, but is explicitly flagged `is_realized_financial_loss=False` with zero capital loss.
2. **Immutable Recommendation Geometry:**
   - The original entry zone, stop loss, Target 1, Target 2, Target 3, validity window, and strategy version are cryptographically signed with a SHA-256 fingerprint (`original_decision_fingerprint`) and permanently frozen in an append-only registry (`recommendations.jsonl`).
   - Trigger levels are never retroactively shifted when market conditions evolve.
3. **Multi-Stock Concurrency & Stream Independence:**
   - Monitoring operates continuously across all universe symbols via tick events and completed 5m candles, decoupled from whichever symbol the operator currently selects on the frontend dashboard.
4. **Resilient Price-Event Mechanics:**
   - **Gap-through-stop Detection:** Captures the actual executed/observed market price and computes exact gap slippage points.
   - **Stale-feed Protection:** Discards ticks with data age > 300 seconds or flagged `is_stale=True`.
   - **Monotonic Sequence Enforcement:** Drops out-of-order exchange timestamps.
   - **Strict Idempotency:** Persists emitted event keys to `events.jsonl`, preventing duplicate triggers across application restarts.
   - **Ambiguous Candle Handling:** Flags bars touching both Stop Loss and Target without fabricating intra-bar trajectories (`AMBIGUOUS_BAR`).
5. **Automatic Failure Investigation & Point-in-Time News:**
   - On `SL_BREACHED`, automatically freezes evidence, computes Maximum Adverse/Favorable Excursion (MAE/MFE), queries point-in-time public news with verifiable URLs, assesses market regime & macro drag, and logs actionable improvements into the self-learning candidate improvement pipeline.

---

## 2. System Architecture & Modules

```
┌─────────────────────────────────────────────────────────────────────────────────────────────┐
│                                     STOCK_BOT CORE                                          │
│                                                                                             │
│   ┌───────────────────────────┐                  ┌──────────────────────────────────────┐   │
│   │   Market Feed (Upstox)    │                  │  Multi-Stock Decision Center         │   │
│   │  Ticks / 5m OHLC Candles  │                  │  (Candidate Intraday Trade Setups)   │   │
│   └─────────────┬─────────────┘                  └──────────────────┬───────────────────┘   │
│                 │                                                   │                       │
│                 ▼                                                   ▼                       │
│   ┌─────────────────────────────────────────────────────────────────────────────────────┐   │
│   │                        TRADE SETUP OUTCOME DETECTION ENGINE                         │   │
│   │                               (trading/outcome)                                     │   │
│   │                                                                                     │   │
│   │  ┌─────────────────────────┐   ┌──────────────────────────┐   ┌───────────────────┐ │   │
│   │  │   Recommendation        │   │    Outcome Engine        │   │    Failure        │ │   │
│   │  │   Outcome Registry      │◄──┤    (Event Detection)     ├──►│    Investigator   │ │   │
│   │  │ (recommendations.jsonl) │   │     (events.jsonl)       │   │ (Root Cause/News) │ │   │
│   │  └─────────────────────────┘   └─────────────┬────────────┘   └───────────────────┘ │   │
│   └──────────────────────────────────────────────┼──────────────────────────────────────┘   │
│                                                  │                                          │
│                                                  ▼                                          │
│   ┌─────────────────────────────────────────────────────────────────────────────────────┐   │
│   │                     DESKTOP SERVER READ MODELS & REST APIS                          │   │
│   │                                                                                     │   │
│   │  • /api/trading/outcome/recommendations    • /api/trading/outcome/summary           │   │
│   │  • /api/trading/outcome/events             • /api/trading/outcome/investigation     │   │
│   │  • /api/trading/outcome/register           • /api/trading/outcome/tick              │   │
│   └──────────────────────────────────────────────┬──────────────────────────────────────┘   │
│                                                  │                                          │
│                                                  ▼                                          │
│   ┌─────────────────────────────────────────────────────────────────────────────────────┐   │
│   │                        OPERATOR DESKTOP USER INTERFACE                              │   │
│   │                                                                                     │   │
│   │  • Multi-Stock Decision Center Cards: Status Badges (🎯 T1/T2/T3 HIT, ⚠️ SL BREACHED)│   │
│   │  • Filter Chips: TARGET HIT, SL BREACHED, ACTIVE MONITORING                         │   │
│   │  • Outcome Telemetry Banner: Counts, Unexecuted Loss = ₹0.00, LIVE BROKER: LOCKED   │   │
│   │  • Root-Cause Failure Diagnosis Modal: 16-Section Empirical Audit + News Provenance │   │
│   └─────────────────────────────────────────────────────────────────────────────────────┘   │
└─────────────────────────────────────────────────────────────────────────────────────────────┘
```

### Module Breakdown:

| Module | Path | Responsibility |
|---|---|---|
| **Contracts** | `trading/outcome/contracts.py` | Data models (`RegisteredRecommendation`, `OutcomeEventRecord`, `RecommendationOutcomeStatus`, `OutcomeEventType`). SHA-256 fingerprinting and safety invariants. |
| **Registry** | `trading/outcome/registry.py` | Thread-safe, persistent recommendation store (`.stock_bot_runtime/outcome_detection/recommendations.jsonl`). Guarantees level immutability. |
| **Investigator** | `trading/outcome/investigation.py` | Deterministic root-cause analysis (`TradeLossDiagnoser`), point-in-time public web news search (`WebSearchProvider`), MAE/MFE computation, and Self-Learning bridge. |
| **Engine** | `trading/outcome/engine.py` | Price-event state machine, stale-feed protection (> 300s), monotonic exchange timestamps, gap-through-stop capture, and historical candle reconciliation. |
| **Server & APIs** | `desktop/server.py` | Exposes REST endpoints (`/api/trading/outcome/*`) for real-time querying, testing, and UI synchronization. |
| **Read Models** | `desktop/read_models.py` | Binds outcome recommendations and telemetry metrics into `MarketDashboardState` on every refresh cycle. |
| **Frontend UI** | `desktop/index.html` | Real-time status badges, outcome filters, telemetry summary banner, and post-breach empirical diagnosis modal. |

---

## 3. State Machines & Separation of Concerns

### A. Recommendation Outcome State Machine
Tracked automatically by the engine across live feed events:
```
           ┌───────────────┐
           │    ACTIVE     │
           └──┬───┬───┬─┬──┘
              │   │   │ │
    ┌─────────┘   │   │ └─────────┐
    │ T1 Crossed  │   │ SL Breach │
    ▼             │   │           ▼
┌──────────────┐  │   │    ┌──────────────┐
│ TARGET 1 HIT │  │   │    │ SL BREACHED  │──► [Trigger Failure Investigation]
└──┬───────────┘  │   │    └──────────────┘    (is_realized_financial_loss = False)
   │ T2 Crossed   │   │
   ▼              │   │
┌──────────────┐  │   │
│ TARGET 2 HIT │  │   │
└──┬───────────┘  │   │
   │ T3 Crossed   │   │ Invalidated / Expired
   ▼              ▼   ▼
┌──────────────┐ ┌─────────────┐ ┌─────────┐
│ TARGET 3 HIT │ │ INVALIDATED │ │ EXPIRED │
└──────────────┘ └─────────────┘ └─────────┘
```

### B. User Executed Trade State Machine (Separate Journal)
Activated ONLY when operator explicitly clicks `ACCEPT TRADE`:
```
┌──────────┐      ┌──────┐      ┌──────────────────┐      ┌────────┐
│ ACCEPTED │ ──►  │ OPEN │ ──►  │ PARTIALLY_CLOSED │ ──►  │ CLOSED │
└──────────┘      └──────┘      └──────────────────┘      └────────┘
```
**Safety Guarantee:** An algorithmic setup breaching Stop Loss is NOT an executed order and causes zero broker capital loss (`Realized Loss = ₹0.00`).

---

## 4. REST API Reference

| Endpoint | Method | Description |
|---|---|---|
| `/api/trading/outcome/summary` | `GET` | Aggregated outcome metrics (Total, Active, Targets Hit, SL Breached, Lock State). |
| `/api/trading/outcome/recommendations` | `GET` | Query registered recommendations with optional `symbol` and `status` filters. |
| `/api/trading/outcome/events` | `GET` | Query append-only event records with optional `symbol` and `decision_id` filters. |
| `/api/trading/outcome/investigation` | `GET` | Retrieve structured 16-section root-cause investigation report for a breached decision. |
| `/api/trading/outcome/register` | `POST` | Register a new actionable recommendation into persistent tracking. |
| `/api/trading/outcome/tick` | `POST` | Feed a real-time price tick for instant multi-stock outcome evaluation. |

---

## 5. Verification & Test Evidence

The comprehensive test suite `tests/trading/test_trade_setup_outcome_detection_engine.py` was executed:

```bash
.venv/bin/pytest tests/trading/test_trade_setup_outcome_detection_engine.py -v
```

### Test Results:
```
tests/trading/test_trade_setup_outcome_detection_engine.py::TestTradeSetupOutcomeDetectionEngine::test_01_recommendation_registration_and_immutability PASSED [  7%]
tests/trading/test_trade_setup_outcome_detection_engine.py::TestTradeSetupOutcomeDetectionEngine::test_02_long_target_crossings_without_premature_termination PASSED [ 15%]
tests/trading/test_trade_setup_outcome_detection_engine.py::TestTradeSetupOutcomeDetectionEngine::test_03_short_target_and_stop_loss_breach PASSED [ 23%]
tests/trading/test_trade_setup_outcome_detection_engine.py::TestTradeSetupOutcomeDetectionEngine::test_04_gap_through_stop_loss_detection PASSED [ 30%]
tests/trading/test_trade_setup_outcome_detection_engine.py::TestTradeSetupOutcomeDetectionEngine::test_05_stale_feed_protection PASSED [ 38%]
tests/trading/test_trade_setup_outcome_detection_engine.py::TestTradeSetupOutcomeDetectionEngine::test_06_out_of_order_exchange_timestamp_rejection PASSED [ 46%]
tests/trading/test_trade_setup_outcome_detection_engine.py::TestTradeSetupOutcomeDetectionEngine::test_07_duplicate_event_prevention_and_idempotency PASSED [ 53%]
tests/trading/test_trade_setup_outcome_detection_engine.py::TestTradeSetupOutcomeDetectionEngine::test_08_ambiguous_ohlc_candle_detection PASSED [ 61%]
tests/trading/test_trade_setup_outcome_detection_engine.py::TestTradeSetupOutcomeDetectionEngine::test_09_historical_candle_reconciliation PASSED [ 69%]
tests/trading/test_trade_setup_outcome_detection_engine.py::TestTradeSetupOutcomeDetectionEngine::test_10_automatic_failure_investigation_on_sl_breach PASSED [ 76%]
tests/trading/test_trade_setup_outcome_detection_engine.py::TestTradeSetupOutcomeDetectionEngine::test_11_market_dashboard_view_model_integration PASSED [ 84%]
tests/trading/test_trade_setup_outcome_detection_engine.py::TestTradeSetupOutcomeDetectionEngine::test_12_separation_of_recommendation_and_actual_trade_state PASSED [ 92%]
tests/trading/test_trade_setup_outcome_detection_engine.py::TestTradeSetupOutcomeDetectionEngine::test_13_desktop_rest_api_outcome_endpoints PASSED [100%]

============================== 13 passed in 3.33s ==============================
```

### Regression Verification:
All existing lifecycle and desktop tests passed without regression:
- `tests/trading/test_trade_acceptance_lifecycle_and_intelligence.py` (13 passed)
- `tests/desktop/test_multi_stock_trade_decision_center.py` (5 passed)
Total: **31 passed in 6.47s**.

---

## 6. Mandatory Safety Invariant Audit

- **Broker Execution:** Physical lock enforced (`STOCK_BOT_LIVE_BROKER_ENABLED=false`).
- **Capital Risk:** Unexecuted recommendation breaches carry `is_realized_financial_loss=False` and Net Realized PnL = ₹0.00.
- **Model Promotion:** SL breach diagnostics are submitted as candidates to the self-learning registry; isolated breaches NEVER mutate production model weights without multi-session walk-forward validation (SL-26 protocol).
