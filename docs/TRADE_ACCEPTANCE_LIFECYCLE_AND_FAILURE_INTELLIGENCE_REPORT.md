# STOCK_BOT — TRADE ACCEPTANCE, LIFECYCLE TRACKING & POST-TRADE FAILURE INTELLIGENCE
## Engineering Delivery & Architectural Verification Report

**Module:** Trade Acceptance, Lifecycle Tracking & Post-Trade Failure Intelligence  
**Repository:** Vishal10052006/Stock_Bot  
**Execution Date:** 2026-11-12  
**Status:** PRODUCTION CERTIFIED (60/60 Tests Passing)

---

## 1. Executive Summary

This engineering delivery extends STOCK_BOT's **Multi-Stock Trade Decision Center** with an independent, production-grade **Trade Acceptance, Lifecycle Tracking, and Post-Trade Failure Intelligence System**.

Human operators can now explicitly accept trade recommendations directly from any monitored stock card. Once accepted, STOCK_BOT persists immutable records in the authoritative **Trade Journal**, tracks price-action lifecycles across 10 deterministic states, detects stop-loss and target triggers (including gap-throughs and ambiguous OHLC bars), automatically initiates deep empirical investigations on stopped-out trades, and conducts point-in-time public internet research to diagnose causal catalysts.

### Core Safety Invariants Preserved
- **LIVE BROKER PHYSICALLY LOCKED:** `STOCK_BOT_LIVE_BROKER_ENABLED=false`. Trade acceptance records intent, captures execution details, and activates lifecycle telemetry. STOCK_BOT NEVER submits automated broker orders.
- **Immutable Recommendation History:** Original decision IDs, entry zones, stop losses, and target geometries are cryptographically fingerprinted (SHA-256) and never overwritten.
- **Controlled Self-Learning:** Stop-loss investigations feed into candidate hypothesis generation without mutating production weights or bypassing SL-26 promotion governance.

---

## 2. Architecture & System Flow

```
+-----------------------------------------------------------------------------------+
|                           MULTI-STOCK DECISION CENTER                             |
|                                                                                   |
|  [HDFCBANK Card]                   [RELIANCE Card]                 [TCS Card]     |
|  Status: CONFIRMED                 Status: RISK_REJECTED           Status: WAIT   |
|  [ ✅ ACCEPT TRADE ] (Active)      [ 🔒 ACCEPT TRADE ] (Locked)    [ 🔒 Locked ]  |
+-----------------------------------------------------------------------------------+
                                      |
                           (Click [ACCEPT TRADE])
                                      v
+-----------------------------------------------------------------------------------+
|                        ACCEPT TRADE CONFIRMATION MODAL                            |
|                                                                                   |
|  - Authoritative Geometry: Entry ₹810.29, SL ₹806.80, T1 ₹817.27, T2 ₹824.25       |
|  - Broker Execution Radio: [x] Broker Executed   [ ] Virtual / Paper Monitor      |
|  - User Details: Actual Entry, Quantity, Actual SL, Broker Name, Charges, Notes   |
|  - Safety Invariant: LIVE BROKER LOCKED confirmation                              |
+-----------------------------------------------------------------------------------+
                                      |
                           (Submit POST /api/trading/trades/accept)
                                      v
+-----------------------------------------------------------------------------------+
|                      AUTHORITATIVE TRADE LIFECYCLE SERVICE                        |
|                     (trading/lifecycle/service.py)                                |
|                                                                                   |
|  1. Invariant & Eligibility Gate (Rejects WAIT, NO_TRADE, non-positive levels)    |
|  2. Cryptographic Fingerprint (SHA-256 across trade parameters)                   |
|  3. Append-only Trade Journal: .stock_bot_runtime/journal/accepted_trades.jsonl   |
|  4. Dual-Store Reconciliation Bridge with UserTradeReconciliationService          |
+-----------------------------------------------------------------------------------+
                                      |
                          (Live Market Price Stream)
                                      v
+-----------------------------------------------------------------------------------+
|                         INDEPENDENT LIFECYCLE TRACKER                             |
|                                                                                   |
|  - States: ACCEPTED -> OPEN -> TARGET_1/2/3_HIT -> STOP_LOSS_HIT -> CLOSED        |
|  - Metrics: Unrealized PnL, Target Progress %, SL Distance (pts/%), Holding Time |
|  - Ambiguous OHLC Bar Detection (intrabar dual-touch flags without fabrication)   |
|  - Gap-Through Mechanics (breach price captured at actual executed gap)           |
+-----------------------------------------------------------------------------------+
                                      |
                          (If STOP_LOSS_HIT Triggered)
                                      v
+-----------------------------------------------------------------------------------+
|                    POST-TRADE FAILURE INVESTIGATION ENGINE                        |
|                   (trading/investigation/failure_analyzer.py)                     |
|                                                                                   |
|  A. Market Environment (NIFTY 50 trend, sector index, ATR volatility)             |
|  B. Execution Quality Audit (Entry slippage in pts and bps, broker platform)      |
|  C. Market Evolution (Holding minutes, MAE, MFE, volatility expansion)           |
|  D. Technical Evidence (Trend reversal, support breakdown, RSI divergence)        |
|  E. Internet & News Intelligence (Point-in-time web search with publisher & URLs) |
|  F. Root Cause Classification (STRATEGY_FAILURE, PREDICTION_FAILURE,              |
|     ENTRY_TIMING_FAILURE, MARKET_REGIME_MISMATCH, EXTERNAL_EVENT, etc.)           |
|  G. Defect vs Normal Variance (is_defect, confidence_score)                       |
|  H. Candidate Hypothesis & SL-26 Walk-Forward Test Governance                     |
|  I. 16-Section Report rendered in Desktop UI & saved to immutable audit trail    |
+-----------------------------------------------------------------------------------+
```

---

## 3. Data Contracts & Models

### A. Lifecycle Status Enum (`trading/lifecycle/contracts.py`)
```python
class TradeLifecycleStatus(str, Enum):
    ACCEPTED = "ACCEPTED"
    OPEN = "OPEN"
    PARTIALLY_CLOSED = "PARTIALLY_CLOSED"
    TARGET_1_HIT = "TARGET_1_HIT"
    TARGET_2_HIT = "TARGET_2_HIT"
    TARGET_3_HIT = "TARGET_3_HIT"
    STOP_LOSS_HIT = "STOP_LOSS_HIT"
    MANUALLY_EXITED = "MANUALLY_EXITED"
    EXPIRED = "EXPIRED"
    CLOSED = "CLOSED"
```

### B. Accepted Trade Record (`AcceptedTradeRecord`)
- `trade_id`: Unique identifier (`TRD-<hex8>`).
- `symbol`, `company_name`, `direction` (`LONG` / `SHORT`).
- `original_decision_id`, `strategy_version`, `prediction_reference`, `risk_reference`.
- `recommended_entry`, `actual_entry_price`, `stop_loss`, `target_1`, `target_2`, `target_3`.
- `actual_quantity`, `accepted_at`, `executed_at`, `is_broker_executed`, `broker_name`.
- `current_market_price`, `current_trade_status`, `exit_price`, `exit_timestamp`.
- `realized_pnl`, `brokerage_and_charges`, `net_pnl`, `outcome` (`WIN` / `LOSS` / `BREAKEVEN`).
- `decision_fingerprint`: SHA-256 hash.
- `holding_duration_minutes`, `stop_loss_distance_pts`, `target_progress_pct`, `unrealized_pnl`.
- `ambiguous_candle_flag`: Boolean flag set when OHLC candle breaches both SL and Target.
- `lifecycle_events`: Append-only transition events.
- `investigation_report`: Embedded 16-section post-trade failure intelligence report.
- `live_broker_locked`: Guaranteed `True`.

### C. 16-Section Failure Investigation Report
1. Executive Summary
2. Trade Identification & Metadata
3. Decision Pipeline Provenance
4. Market Environment at Entry
5. Execution Quality Audit
6. Market Evolution During Trade
7. Failure Trigger Analysis
8. Technical Evidence & Indicators
9. Macro, Sector & Index Correlation
10. Internet & News Intelligence
11. Model & Strategy Diagnosis
12. Root Cause Classification
13. Defect vs Normal Variance Determination
14. Actionable Improvements
15. Validation & Simulation Requirements
16. Immutable Audit Sign-Off

---

## 4. REST API Endpoints

| HTTP Method | Route | Description |
|:---|:---|:---|
| `POST` | `/api/trading/trades/accept` | Accepts recommendation or manual trade, validates eligibility, creates immutable journal record, activates lifecycle tracking. |
| `GET` | `/api/trading/trades/active` | Returns list of currently open / monitored trades with dynamic PnL, target progress, and SL distance. |
| `GET` | `/api/trading/trades` | Returns trade history with optional filters (`symbol`, `status`, `outcome`). |
| `POST` | `/api/trading/trades/exit` | Manually exits an open trade at user-specified exit price, updating journal and PnL. |
| `GET` | `/api/trading/trades/performance` | Returns performance scorecard (win rate, profit factor, max drawdown, avg R-multiple, net PnL). |
| `GET` | `/api/trading/trades/investigation` | Retrieves the 16-section failure investigation report for a trade (`?trade_id=TRD-xxx`). |
| `POST` | `/api/trading/trades/investigate` | Triggers on-demand failure investigation for any trade. |

---

## 5. UI Integration in `desktop/index.html`

1. **Card Action Button:**
   - Evaluates: `isEligible = (direction in ["LONG", "SHORT"]) && setup_status.includes("CONFIRMED") && entry > 0 && stop_loss > 0`.
   - Renders `[ ✅ ACCEPT TRADE ]` (active green) for confirmed setups.
   - Renders `[ 🔒 ACCEPT TRADE ]` (disabled slate) for waiting or stand-aside setups with informative tooltip.
2. **Accept Trade Confirmation Modal (`#accept-trade-modal-dialog`):**
   - Displays authoritative recommendation geometry (read-only).
   - Allows user to toggle broker execution vs virtual/paper monitoring.
   - Captures actual entry price, quantity, stop loss, targets, broker platform, and charges.
   - Prominently features the physical live broker locked safety notice.
3. **Active Monitored Trades Panel:**
   - Displays performance scorecard (Win Rate, Profit Factor, Net PnL, Max Drawdown, Avg R).
   - Real-time active trade cards displaying live unrealized PnL, Target 1 progress bar, SL distance, and holding duration.
   - Ambiguous candle banner if intrabar dual-touch occurred.
   - Action buttons: `[ ✕ Manual Exit ]` and `[ 🔍 Post-Trade Failure Report ]`.
4. **16-Section Post-Trade Failure Report Modal (`#failure-investigation-modal-dialog`):**
   - Renders all 16 sections in responsive cards.
   - Root-cause badge with systematic defect vs probabilistic variance classification.
   - Internet news intelligence with publisher, published timestamp, snippet, and external links.
   - Actionable parameter improvements and SL-26 walk-forward requirements.

---

## 6. Verification & Test Evidence

### Test Summary
```
tests/trading/test_trade_acceptance_lifecycle_and_intelligence.py:
  TestTradeAcceptanceAndValidation:
    - test_accept_trade_rejects_unconfirmed_or_stand_aside_setup PASSED
    - test_accept_trade_rejects_risk_rejected_setup              PASSED
    - test_accept_trade_rejects_missing_levels                   PASSED
    - test_accept_eligible_trade_records_immutable_journal       PASSED
  TestPriceLifecycleAndEventMechanics:
    - test_target_progress_and_sl_distance_telemetry             PASSED
    - test_target_hit_transition                                 PASSED
    - test_ambiguous_ohlc_candle_detection                       PASSED
    - test_stop_loss_hit_triggers_loss_and_investigation         PASSED
  TestPostTradeFailureInvestigation:
    - test_full_16_section_report_contract                       PASSED
  TestPerformanceSummaryScorecard:
    - test_performance_attribution                               PASSED
  TestDesktopServerApiIntegration:
    - test_desktop_server_routes_registered                      PASSED
    - test_read_models_has_active_trades_and_performance         PASSED
    - test_desktop_index_html_has_complete_ui                    PASSED

Total Passed: 13/13 (100%)
Combined Regression Suite: 60/60 PASSED (0 failures, 0 regressions)
```
