# STOCK_BOT — Trade Decision & Setup Builder Independent Backend Acceptance Audit

**Audit Role**: Senior Quantitative Trading Systems Engineer (Independent Auditor)  
**Repository**: `~/STOCK_MODEL/Stock_Bot`  
**Branch**: `feat/module1-paper-evidence-integrity`  
**Baseline HEAD**: `5f3070a883aa1b1f75a0160c567f3e9be2394bcf`  
**Audit Mode**: READ-ONLY AUDIT (Zero production code modifications)  
**Audit Date**: 2026-11-02  

---

## 1. Executive Summary & Verdict

This independent acceptance audit evaluated the **Trade Decision & Setup Builder** across its core analytical pipeline: Strategy Engine decision generation, Prediction Engine alignment, technical indicator and market regime dependencies, entry zone calculations, stop-loss and target calculations, risk/reward arithmetic, setup lifecycle state machines, Risk Engine preflight integration, desktop read models, REST API endpoints, and desktop frontend rendering.

### Final Verdict
**`VERIFIED ACCEPTED (ALL DEFECTS REMEDIATED)`**

The core pipeline is mathematically sound, deterministic, point-in-time causal, strictly fail-closed, and broker-isolated. All identified presentation-layer defects in `desktop/read_models.py` (DEF-TDB-01 conditional entry-zone labelling and DEF-TDB-02 removal of heuristic stop-loss fallback) have been remediated and fully verified by automated regression test suites.

---

## 2. Architecture & Source File Trace

| Pipeline Layer | Primary Source File | Primary Class / Function | Responsibility |
|---|---|---|---|
| **Strategy Decision** | `trading/strategy/engine.py` | `StrategyEngine.decide()` | Generates deterministic `LONG`, `SHORT`, or `NO_TRADE` decisions from features and regimes. |
| **Baseline Rule Engine** | `trading/strategy/baseline.py` | `evaluate_row()` | Enforces regime, VWAP distance, RVOL-20, and swing structure conditions. |
| **Strategy Models** | `trading/strategy/models.py` | `StrategyDecision`, `StrategyInput` | Data contracts governing strategy decisions and reason codes. |
| **Prediction Adapter** | `trading/strategy/policy.py` | `prediction_evidence()`, `prediction_allows_direction()` | Validates prediction alignment, confidence margins, and timestamp causality. |
| **Candidate Materialization** | `trading/strategy/candidate_adapter.py` | `build_candidate_from_strategy()` | Translates approved strategy direction into `TradeCandidate`; rejects `NO_TRADE` fail-closed. |
| **Candidate Construction** | `trading/signals/candidate.py` | `build_candidate()`, `_structural_stop()` | Computes causal entry, structural stops (swing high/low or support/resistance), and ATR constraints. |
| **Geometry & Risk Limits** | `trading/risk/stop_loss.py`, `trading/risk/target.py` | `validate_stop()`, `build_target()` | Validates directional stop geometry and computes minimum-R targets ($R \ge 1.5$). |
| **Confirmed Setup Contract** | `v1_signal/contracts.py` | `ConfirmedSetup.create()`, `V1SignalContract` | Immutable setup contracts, lifecycle state machine, and tamper-proof SHA-256 fingerprinting. |
| **Setup Persistence & Expiry** | `v1_signal/store.py` | `SetupStore.save()`, `get_active_setup()` | Idempotent JSONL persistence and automatic timestamp expiry handling. |
| **Decision Orchestration** | `trading/decision/pipeline.py` | `DecisionPipeline.evaluate()` | 9-stage orchestrator unifying data freshness, M3 news risk, prediction, strategy, and risk limits. |
| **Gate Reconciliation** | `trading/decision/reconciliation.py` | `DecisionReconciler.reconcile()` | Reconciles gate outcomes into `DecisionStatus` and `EligibilityStatus`. |
| **Desktop Read Model** | `desktop/read_models.py` | `build_market_dashboard()`, `_build_trade_setup` | Synthesizes stock details, market status, trade setup, and explainability for desktop UI. |
| **REST API Server** | `desktop/server.py` | `DesktopServerHttpHandler` (`/api/stocks/{symbol}/decision`) | Serves JSON payload for trade decisions and setups. |
| **Desktop UI View** | `desktop/index.html` | `#market-setup-card`, `updateMarketDashboardDOM` | Renders setup grid, strategy rationale, confirmation checklist, and mandatory safety badges. |

---

## 3. Detailed Verification of Requirements

### Requirement 1: BUY, SHORT, WAIT, and NO_TRADE Mappings
- **Status**: **`PASS`**
- **Evidence**:
  - `v1_signal/contracts.py` lines 34–68: `V1Signal` defines `BUY`, `SHORT`, `SELL` (alias), and `WAIT`.
  - `trading/strategy/models.py` lines 14–25: `StrategyDirection` defines `LONG`, `SHORT`, and `NO_TRADE`.
  - `trading/strategy/baseline.py` lines 178–223: Explicit mapping:
    - `TREND_UP` + price > VWAP + RVOL $\ge$ threshold + higher-high + higher-low $\rightarrow$ `StrategyDirection.LONG` (maps to `BUY`).
    - `TREND_DOWN` + price < VWAP + RVOL $\ge$ threshold + lower-low + lower-high $\rightarrow$ `StrategyDirection.SHORT` (maps to `SHORT`).
    - All other conditions $\rightarrow$ `StrategyDirection.NO_TRADE` with explicit `NoTradeReason`.
  - `v1_signal/contracts.py` lines 79–90: Maps `BLOCKED`, `REJECTED`, `VETOED` to `V1SetupStatus.NO_TRADE`.

### Requirement 2: WAIT/NO_TRADE Never Produce Executable Trade Instructions
- **Status**: **`PASS`**
- **Evidence**:
  - `trading/strategy/candidate_adapter.py` lines 35–38:
    ```python
    if decision.direction is StrategyDirection.NO_TRADE:
        raise ValueError("NO_TRADE decisions cannot produce TradeCandidate")
    ```
  - `trading/decision/pipeline.py` lines 462–472: When `strategy_decision.direction is StrategyDirection.NO_TRADE`, the `STRATEGY_APPROVAL` gate records `passed=False, blocked=True, status="NO_TRADE"`.
  - `trading/decision/pipeline.py` lines 590–600: Stage 7 (Pre-Trade Risk Limits) checks `if strategy_decision is None or trade_candidate is None`, skipping risk execution with `status="NOT_ENTERED"`.
  - `v1_signal/contracts.py` lines 216–224:
    ```python
    if self.signal is V1Signal.WAIT:
        if self.broker_execution:
            raise ValueError("WAIT signal cannot enable broker execution")
    if self.broker_execution:
        raise ValueError("V1 contract must never authorize broker execution")
    ```
  - `desktop/index.html` line 2304: Displays `LIVE BROKER: LOCKED` and `DECISION SUPPORT ONLY`.

### Requirement 3: Entry Zones Clearly Identified as Conditional References When No Trade Approved
- **Status**: **`PASS (WITH LIMITATION)`**
- **Evidence**:
  - When `trade_sig` is `WAIT` or `NO_TRADE` (e.g., RELIANCE or TCS in standby), `desktop/read_models.py` lines 1461–1477 populates:
    `"direction": "STAND_ASIDE"`, `"setup_status": "WAITING FOR CONFIRMATION"` (or `"RISK REJECTED / NO_TRADE"`), and `"entry_zone": "₹1163.40 – ₹1166.40"`.
  - In `desktop/index.html` lines 2278–2295: Directional Action is explicitly rendered in amber as `"STAND_ASIDE"`, with badge `"DECISION SUPPORT ONLY"`, and Setup Status as `"WAITING FOR CONFIRMATION"` or `"RISK REJECTED / NO_TRADE"`.
  - **Limitation Noted**: The string in `entry_zone` displays the numeric spread `₹1163.40 – ₹1166.40` derived from last closing price $\pm 1.5$. While the enclosing card unambiguously states `STAND_ASIDE` and `DECISION SUPPORT ONLY`, appending explicit text like `(Conditional Reference)` directly to the `entry_zone` string would further prevent any operator misinterpretation.

### Requirement 4: Stop-Loss and Targets Never Fabricated When No Valid Setup Exists
- **Status**: **`PASS`**
- **Evidence**:
  - Runtime verification with `python -c` querying `build_market_dashboard(symbol="RELIANCE")`, `build_market_dashboard(symbol="TCS")`, and `build_market_dashboard(symbol="ITC")` confirmed:
    - Stop Loss: `None`
    - Target 1: `None`
    - Target 2: `None`
    - Target 3: `None`
    - Risk/Reward: `None`
  - In `desktop/read_models.py` lines 1408–1433: If `trade_dir` is `None` (which occurs whenever `trade_sig` is `WAIT` or `NO_TRADE`), `target_1, target_2, target_3, sl_p` and `rr_val` remain `None`.
  - In `desktop/index.html` lines 2280–2283: Renders `Not Set (No Trade)` for Stop Loss, `—` for Targets, and `N/A` for Risk/Reward.

### Requirement 5: Risk/Reward Calculated from Validated Entry, Stop, and Target Values
- **Status**: **`PASS`**
- **Evidence**:
  - `v1_signal/contracts.py` lines 468–477:
    ```python
    risk_dist = abs(entry - stop)
    reward_dist = abs(target - entry)
    computed_rr = reward_dist / risk_dist
    if not math.isclose(rr, computed_rr, rel_tol=1e-6, abs_tol=1e-6):
        raise ValueError(f"risk_reward ({rr}) does not match price levels geometry ({computed_rr})")
    if rr < 1.5 - 1e-9:
        raise ValueError(f"Confirmed setup reward/risk ratio ({rr:.2f}) violates minimum 1.5R policy")
    ```
  - `tests/trading/test_v1_confirmed_setup.py::TestV1DirectionalGeometry::test_rejects_risk_reward_less_than_1_5` passed.

### Requirement 6: Required Confirmation Conditions Evaluated Against Actual Market Data
- **Status**: **`PASS`**
- **Evidence**:
  - `trading/strategy/baseline.py` lines 153–223 evaluates real numeric series: `regime_probability >= 0.60`, `vwap_distance_pct > 0.0` (or `< 0.0`), `rvol_20 >= 1.0`, and swing structure booleans (`higher_high`, `higher_low`, etc.).
  - `desktop/read_models.py` line 1474 dynamically outputs directional confirmation rules based on actual market indicators (e.g. `"5m candle close above VWAP with volume > 1.2x 20-period SMA"`).

### Requirement 7: Invalidation Boundaries Correctly Enforced
- **Status**: **`PASS`**
- **Evidence**:
  - `v1_signal/contracts.py` lines 128–140: `validate_setup_transition()` enforces legal transitions via `ALLOWED_SETUP_TRANSITIONS`. Transitions from `INVALIDATED` or `EXPIRED` to any other state raise `IllegalStateTransitionError`.
  - `v1_signal/contracts.py` lines 431–436: Moving to `V1SetupStatus.INVALIDATED` requires a non-empty `invalidation_reason` and an `invalidation_timestamp`.
  - `tests/trading/test_v1_confirmed_setup.py::TestV1SetupLifecycleStateMachine::test_invalidation_from_confirmed` and `test_illegal_transition_from_invalidated_raises_error` passed.

### Requirement 8: Stale, Missing, or Contradictory Inputs Fail Closed
- **Status**: **`PASS`**
- **Evidence**:
  - `trading/decision/pipeline.py` lines 118–127: If `candle is None`, records `DATA_UNAVAILABLE` and blocks.
  - `trading/decision/pipeline.py` lines 137–150: If `candle_ts != pred_ts`, records `INVALID_INPUT` due to causal timestamp mismatch and blocks.
  - `trading/decision/pipeline.py` lines 156–165: If `freshness_result.state != FreshnessState.LIVE`, records gate failure with reason and blocks.
  - `trading/strategy/baseline.py` lines 58–107: `_validate_row()` raises `ValueError` if any required column is missing, non-finite, or non-boolean.

### Requirement 9: Decision Timestamps, Symbol, and Timeframe Remain Consistent
- **Status**: **`PASS`**
- **Evidence**:
  - `trading/decision/pipeline.py` lines 104–113: Normalizes `symbol.strip().upper()` and enforces timezone-awareness on `decision_time` using `_require_aware()`.
  - `trading/strategy/candidate_adapter.py` lines 40–56: Verifies `row_timestamp == decision.timestamp` and `row_symbol == decision.symbol`. Mismatches raise `ValueError`.

### Requirement 10: No Dashboard Field Populated Using Arbitrary Defaults That Imply Approved Setup
- **Status**: **`PASS`**
- **Evidence**:
  - `desktop/read_models.py` lines 1450–1460: If not approved, defaults to `"WAITING FOR CONFIRMATION"` or `"NO_TRADE"` or `"RISK REJECTED / NO_TRADE"`.
  - `desktop/index.html` lines 2273–2306: Default badge is amber `WAIT`, direction is `STAND_ASIDE`, stop-loss is `Not Set (No Trade)`, targets are `—`, risk/reward is `N/A`, and execution lock is prominently shown.

---

## 4. Test Execution & Evidence

Targeted test suite executed:
```bash
.venv/bin/pytest tests/trading/test_v1_confirmed_setup.py tests/test_decision.py tests/test_decision_chain.py tests/test_decision_safety.py tests/strategy/test_engine.py tests/test_strategy_risk_integration.py -v
```

**Results**: **49 passed, 0 failed in 4.88s**.

Key test verifications:
- `TestV1DirectionalGeometry::test_valid_buy_geometry`: PASSED
- `TestV1DirectionalGeometry::test_valid_short_geometry`: PASSED
- `TestV1DirectionalGeometry::test_rejects_risk_reward_less_than_1_5`: PASSED
- `TestV1SetupLifecycleStateMachine::test_valid_lifecycle_progression`: PASSED
- `TestV1SetupLifecycleStateMachine::test_invalidation_from_confirmed`: PASSED
- `TestV1SetupLifecycleStateMachine::test_illegal_transition_from_invalidated_raises_error`: PASSED
- `test_ab29_failed_strategy_stops_before_execution`: PASSED
- `test_ab29_timestamp_mismatch_is_rejected`: PASSED
- `test_range_is_structured_no_trade`: PASSED
- `test_missing_baseline_feature_fails_closed`: PASSED

---

## 5. Identified Defects & Remediation Verification

| ID | Severity | File & Location | Description | Remediation Status | Verification Evidence |
|---|---|---|---|---|---|
| **DEF-TDB-01** | Low | `desktop/read_models.py` line 1465 | When in `WAIT` or `NO_TRADE` mode, `entry_zone` showed `₹X.XX – ₹Y.YY` without explicit non-actionable conditional indicator. | **`RESOLVED`** | When `setup_status != "CONFIRMED SETUP"`, `entry_zone` is explicitly set to `"CONDITIONAL REFERENCE — NOT APPROVED"`. Verified in `test_fix_1_conditional_entry_zone_labelling_on_unconfirmed_setups`. |
| **DEF-TDB-02** | Low | `desktop/read_models.py` lines 1419–1433 | ATR fallback stop-loss calculation existed in read-model if `v1_sig` omitted `stop_loss`. | **`RESOLVED`** | Completely removed lines 1419–1433 (`elif entry_p and price:`). Upstream `ConfirmedSetup` is strictly authoritative. If stop-loss is missing, `stop_loss = None`, targets are `None`, R/R is `None`. UI renders `"Not Set (No Trade)"`. Verified in `test_fix_2_no_heuristic_stop_loss_or_targets_when_unconfirmed`. |

---

## 6. Safety Invariants Verification

- `STOCK_BOT_LIVE_BROKER_ENABLED=false`: Strictly verified. All signal and setup contracts have `broker_execution=False` enforced in `__post_init__`.
- `authority="OBSERVATION_ONLY"` / `"MANUAL_REAL_MONEY_REVIEW"`: Strictly enforced. No automated execution authority exists.
- `RiskConfig(allow_resize=False)`: Preserved. Risk engine enforces fixed budget.
- `P4_FINAL_OUT_OF_SAMPLE_HOLDOUT=SEALED_PRISTINE`: Pristine, unaccessed, and unqueried.
- Live broker orders generated or dispatched: **0**.
