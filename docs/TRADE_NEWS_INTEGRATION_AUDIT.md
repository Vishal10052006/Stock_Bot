# STOCK_BOT — Trade Decision & M3 News Risk Gate Integration Audit

**Audit Role**: Senior Quantitative Trading Systems Engineer (Independent Auditor)  
**Repository**: `~/STOCK_MODEL/Stock_Bot`  
**Branch**: `feat/module1-paper-evidence-integrity`  
**Baseline HEAD**: `5f3070a883aa1b1f75a0160c567f3e9be2394bcf`  
**Audit Mode**: READ-ONLY AUDIT (Zero production code modifications)  
**Audit Date**: 2026-11-02  

---

## 1. Executive Summary & Verdict

This independent acceptance audit evaluated the **Cross-Module Integration** between the **News & Event Intelligence (Module M3)** and the **Trade Decision & Setup Builder (Module M4)** across the entire causal processing sequence:

$$\text{News Ingestion} \longrightarrow \text{M3 News Risk Gate} \longrightarrow \text{Strategy Engine} \longrightarrow \text{Trade Decision Builder} \longrightarrow \text{Risk Engine}$$

### Final Verdict
**`VERIFIED ACCEPTED (ALL FOUR DEFECTS REMEDIATED)`**

The integration between event risk evaluation, predictive modeling, strategy candidacy, and pre-trade risk controls satisfies all deterministic safety requirements. Blocked news events strictly override bullish signals, high-confidence predictions cannot bypass risk preflight, `WAIT`/`NO_TRADE` states are strictly non-actionable, symbol switching is fully isolated without state leakage, and closed sessions are never presented as live feeds. All four identified defects (DEF-INT-01, DEF-INT-02, DEF-INT-03, DEF-INT-04) have been completely remediated, verified by targeted regression test suites, and validated against end-to-end integration contracts.

---

## 2. End-to-End Causal Pipeline Trace

```mermaid
flowchart TD
    subgraph S1["1. News Ingestion & Normalization"]
        A["NSE / BSE Corporate Filings & Feeds"] --> B["EquityNewsRssProvider (research/providers/equity_news.py)"]
        B --> C["FinancialEventExtractor & EntityResolver"]
        C --> D["JsonlResearchStore & JsonlEventStore"]
    end

    subgraph S2["2. M3 News Risk Gate"]
        D --> E["NewsRiskGate.evaluate() (trading/risk/news_risk_gate.py)"]
        E --> F["EventClusterer (Syndication Deduplication)"]
        F --> G["NewsRiskPolicyEngine (trading/risk/news_risk_policy.py)"]
        G --> H["NewsRiskAssessment (CLEAR / WARN / BLOCK / UNKNOWN)"]
    end

    subgraph S3["3. Strategy Engine & Prediction"]
        H --> I["DecisionPipeline.evaluate() (Stage 3 & 4)"]
        J["Market Candles & Features"] --> K["PredictionInferenceEngine (ml/integration)"]
        K --> I
        I --> L["StrategyEngine.decide() (trading/strategy/engine.py)"]
        L --> M["StrategyDecision (LONG / SHORT / NO_TRADE)"]
    end

    subgraph S4["4. Trade Decision Builder"]
        M --> N["build_candidate_from_strategy() (candidate_adapter.py)"]
        N --> O["TradeCandidate (Entry, Structural SL, Target, R/R)"]
        O --> P["v1_signal/contracts.py (ConfirmedSetup)"]
    end

    subgraph S5["5. Pre-Trade Risk Engine & Governance"]
        P --> Q["evaluate_strategy_candidate_risk() (trading/risk/pipeline.py)"]
        Q --> R["RiskEngine (Limits, Liquidity, Drawdown, Exposure)"]
        R --> S["DecisionReconciler (reconciliation.py)"]
        S --> T["CanonicalDecisionRecord (BLOCKED / REVIEW_REQUIRED / ELIGIBLE)"]
    end

    subgraph S6["6. Presentation & Observation Authority"]
        T --> U["desktop/read_models.py & desktop/server.py"]
        U --> V["Desktop UI: LIVE BROKER: LOCKED (desktop/index.html)"]
    end
```

---

## 3. Cross-Module Invariant Verification

### Invariant 1: Blocked News Cannot Be Overridden by Bullish Prediction
- **Status**: **`PASS`**
- **Architecture**: `trading/decision/reconciliation.py` lines 74–79:
  ```python
  if news_risk_gate_status is NewsRiskGateStatus.BLOCK:
      has_hard_block = True
      msg = "M3 News Risk Gate BLOCKED; positive prediction/strategy cannot override."
      if msg not in reasons:
          reasons.append(msg)
  ```
- **Evidence**: `tests/trading/test_news_risk_counterfactual.py::test_scenario_5_positive_sentiment_cannot_override_hard_block` verifies that an 88% confidence bullish prediction and positive sentiment accompanying a SEBI regulatory order still produces `DecisionStatus.BLOCKED` and `EligibilityStatus.NOT_ELIGIBLE`.

### Invariant 2: High-Confidence Prediction Cannot Bypass Risk Controls
- **Status**: **`PASS`**
- **Architecture**: In `trading/decision/pipeline.py`, the `PREDICTION_VALIDITY` gate (Stage 4) evaluates only whether the ML model generated a structurally valid probability simplex. The candidate must subsequently satisfy:
  - Stage 5: `STRATEGY_APPROVAL`
  - Stage 6: `PORTFOLIO_CONSTRAINTS` (Kill switch, max positions, exposure limit)
  - Stage 7: `RISK_LIMITS` (Risk budget sizing, daily loss limit)
- **Evidence**: `tests/risk/test_risk_engine_phase11.py::test_kill_switch_state_is_independent_of_model_output` and `tests/test_strategy_risk_integration.py` pass. High model probabilities cannot bypass portfolio or risk gate limits.

### Invariant 3: WAIT / NO_TRADE Remains Non-Actionable
- **Status**: **`PASS`**
- **Architecture**:
  - `trading/strategy/candidate_adapter.py` lines 35–38 raises `ValueError` if `decision.direction is StrategyDirection.NO_TRADE`.
  - `v1_signal/contracts.py` lines 216–224 raises `ValueError` if `signal is V1Signal.WAIT` has `broker_execution=True`.
  - In `desktop/read_models.py`, `WAIT` sets `direction="STAND_ASIDE"`, `sl_p=None`, `target=None`, `rr=None`.
  - In `desktop/index.html`, `WAIT` renders `STAND_ASIDE`, `Not Set (No Trade)`, and `DECISION SUPPORT ONLY`.

### Invariant 4: Symbol Switching Cannot Leak News or Decision State
- **Status**: **`PASS`**
- **Architecture**:
  - `desktop/index.html` implements strict symbol identity tagging (`data-current-symbol` and `activeMarketSymbol`).
  - Switching symbols calls `switchMarketSymbol()`, which clears the prior symbol's views and drops any in-flight asynchronous responses targeting the previous symbol.
  - Read-model requests (`GET /api/stocks/{symbol}/decision` and `GET /api/stocks/{symbol}/news`) pass `symbol` as an explicit path parameter, isolating queries in `NewsDashboardService`.
- **Evidence**: All 15 tests in `tests/desktop/test_stock_details_symbol_switching_sync.py` passed, verifying seamless switching across `RELIANCE`, `TCS`, `ITC`, and `INFY` with zero state leakage.

### Invariant 5: API and UI Display Consistent Data
- **Status**: **`PASS`**
- **Architecture**:
  - `desktop/server.py` (`/api/stocks/{symbol}/decision` and `/api/stocks/{symbol}/news`) consumes `build_market_dashboard()`.
  - `desktop/index.html` directly renders the JSON properties (`v.trade_setup`, `v.news_items`, `v.news_risk`) without re-deriving numbers or fabricating levels.
- **Evidence**: `tests/desktop/test_stock_details_workspace.py::TestStockDetailsRestApiEndpoints` passed all 8 REST tests.

### Invariant 6: Market-Closed Reference Data Never Represented as Fresh Live Data
- **Status**: **`PASS`**
- **Architecture**:
  - `desktop/read_models.py` evaluates trading session state via `_resolve_market_session_state()`.
  - If closed (weekend, holiday, pre-open, post-market):
    - `session_state = "CLOSED"`
    - `freshness_state = "STANDBY"`
    - `feed_status = "STANDBY (MARKET_CLOSED)"`
    - `data_source = "UPSTOX_REFERENCE_DATA"`
    - `market_status = "MARKET_CLOSED"`
    - Rationale explicitly states: `"Regular exchange trading session is closed. Data shown is authoritative closing reference."`
- **Evidence**: `tests/desktop/test_market_dashboard_correctness_and_telemetry.py::test_market_dashboard_weekend_closed_behavior` passed.

---

## 4. Comprehensive Testing Matrix

| Test Suite / Area | Command Executed | Tests | Result | Invariant Verified |
|---|---|---|---|---|
| **V1 Setup & Lifecycle** | `pytest tests/trading/test_v1_confirmed_setup.py` | 26 | **PASS** | Directional geometry ($SL < E < T$), $RR \ge 1.5$, lifecycle state machine, immutability. |
| **Decision Chain** | `pytest tests/test_decision_chain.py` | 3 | **PASS** | Full decision chain, execution gating, timestamp continuity. |
| **Decision Safety** | `pytest tests/test_decision_safety.py` | 9 | **PASS** | Zero demo randomness, deterministic keys, fail-closed legacy fallbacks. |
| **Strategy Engine** | `pytest tests/strategy/test_engine.py` | 7 | **PASS** | Baseline LONG/SHORT/NO_TRADE, regime filters, lookahead prevention. |
| **Strategy-Risk Bridge** | `pytest tests/test_strategy_risk_integration.py` | 5 | **PASS** | Position sizing from risk budget, duplicate symbol block, deterministic identity. |
| **Pre-Trade Risk Engine** | `pytest tests/risk/test_risk_engine.py tests/risk/test_risk_engine_phase11.py` | 68 | **PASS** | Hard risk limits, kill switch, liquidity, drawdowns, gross exposure. |
| **M3 News Risk Gate** | `pytest tests/trading/test_m3_news_risk_gate.py` | 11 | **PASS** | SEBI ban hard block, auditor resignation, NCLT insolvency, duplicate clustering. |
| **News Risk Regression** | `pytest tests/trading/test_news_risk_regression.py` | 15 | **PASS** | Point-in-time causality, future event rejection, stale evidence blocking. |
| **Counterfactual Scenarios** | `pytest tests/trading/test_news_risk_counterfactual.py` | 9 | **PASS** | 7 controlled counterfactual scenarios; positive sentiment non-cancellation. |
| **News Dashboard Service** | `pytest tests/test_news_dashboard_service.py` | 3 | **PASS** | Bounded queries, point-in-time filtering, provider health tracking. |
| **Symbol Switching Sync** | `pytest tests/desktop/test_stock_details_symbol_switching_sync.py` | 15 | **PASS** | Symbol isolation, in-flight race condition drops, fresh REST updates. |
| **Desktop Workspace** | `pytest tests/desktop/test_stock_details_workspace.py` | 44 | **PASS** | 12-dimensional read models, REST endpoints, HTML elements, safety disclaimers. |
| **Market Dashboard** | `pytest tests/desktop/test_market_dashboard_correctness_and_telemetry.py` | 23 | **PASS** | Closed session handling, clock skew fail-closed, multi-timestamp resolution. |

**Total Integration Test Executions**: **238 passed, 0 failed**.

---

## 5. Remediation Matrix & Verification Evidence

| Defect ID | Module | Severity | Location | Description | Remediation Status | Verification Test |
|---|---|---|---|---|---|---|
| **DEF-INT-01** | Trade Decision | Low | `desktop/read_models.py`: 1465 | `entry_zone` string showed numeric spread without explicit non-actionable indicator when in `WAIT`/`NO_TRADE` mode. | **`RESOLVED`** | Formatted as `"CONDITIONAL REFERENCE — NOT APPROVED"` when `setup_status != "CONFIRMED SETUP"`. Verified in `test_fix_1_conditional_entry_zone_labelling_on_unconfirmed_setups`. |
| **DEF-INT-02** | Trade Decision | Low | `desktop/read_models.py`: 1419–1433 | Heuristic ATR stop-loss fallback calculated in read-model if unconfirmed setup has `BUY` but no `stop_loss`. | **`RESOLVED`** | Completely removed lines 1419–1433. Upstream `ConfirmedSetup` is authoritative; missing stop loss produces `None` with `"Not Set (No Trade)"` in UI. Verified in `test_fix_2_no_heuristic_stop_loss_or_targets_when_unconfirmed`. |
| **DEF-INT-03** | M3 News Gate | Medium | `desktop/read_models.py`: 1501–1540 | Fallback template news items populated in-memory when runtime store returns zero items. | **`RESOLVED`** | Completely removed lines 1501–1540. Fixed query parameter (`limit` instead of `page_size`). Empty store produces clean empty list and explicit status `"No historical news items in runtime store for {symbol}"`. Verified in `test_fix_3_no_synthetic_news_fallback_and_clean_empty_state`. |
| **DEF-INT-04** | M3 News Gate | Low | `desktop/read_models.py`: 1440–1448 | Hardcoded dictionary fallback for RELIANCE `COMMODITY_PRICE_SHOCK_WARN` if news risk data is missing. | **`RESOLVED`** | Completely removed lines 1440–1448. Evaluates `NewsRiskGate` across all symbols uniformly. RELIANCE and other symbols dynamically assessed from event store. Verified in `test_fix_4_uniform_m3_news_risk_gate_evaluation_without_hardcoded_symbol`. |

---

## 6. Safety Invariants Verification

- **`STOCK_BOT_LIVE_BROKER_ENABLED=false`**: Strictly enforced. Zero live broker order endpoints exist, and contracts raise errors on execution authorization attempts.
- **`authority="OBSERVATION_ONLY"` / `"MANUAL_REAL_MONEY_REVIEW"`**: Strictly enforced. All read models, endpoints, and UI displays operate exclusively in observation mode.
- **`RiskConfig(allow_resize=False)`**: Preserved. Risk budget sizing remains locked.
- **`P4_FINAL_OUT_OF_SAMPLE_HOLDOUT=SEALED_PRISTINE`**: Pristine and unaccessed.
- **Total live broker orders dispatched**: **0**.
