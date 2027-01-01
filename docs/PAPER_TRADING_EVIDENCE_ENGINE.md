# STOCK_BOT — Paper Trading Evidence & Operational Reliability Engine

**Document Version:** 1.0.0  
**Status:** IMPLEMENTED & AUDITED  
**System Architecture:** Deterministic Event-Sourced Paper Trading, Financial Reconciliation & Reliability Telemetry  
**Target Repository:** `~/STOCK_MODEL/Stock_Bot`  
**Target Packages:** `trading/paper/evidence/`, `trading/paper/`, `desktop/`

---

## 1. Architectural Role & Executive Summary

The **Paper Trading Evidence & Operational Reliability Engine** establishes an independently auditable, mathematically verified foundation for simulated execution in STOCK_BOT. Operating strictly in paper-trading and live-observation modes, the engine guarantees that all simulated trades, state transitions, regulatory charges, and portfolio cash movements are deterministically tracked, verified, and reconciled down to sub-rupee precision without live broker order dispatch.

### Strict Governance & Safety Invariants
1. `STOCK_BOT_LIVE_BROKER_ENABLED=false` remains unconditionally locked.
2. Authority remains fixed to `OBSERVATION_ONLY`.
3. Position sizing remains frozen via `RiskConfig(allow_resize=False)`.
4. Holdout partition `P4_FINAL_OUT_OF_SAMPLE_HOLDOUT` (`2026-09-16` to `2026-10-24`) remains strictly `SEALED_PRISTINE`.
5. Four evidence domains (Historical Backtest, Out-of-Sample P3, Paper Trading, Live Observation) remain strictly segregated; blended performance metrics are prohibited.

---

## 2. System Architecture & Components

The engine is modularized within `trading/paper/evidence/`:

```
trading/paper/evidence/
├── __init__.py                  # Package exports
├── contracts.py                 # Immutable dataclasses, lifecycle states, realism config
├── lifecycle_engine.py          # State machine, event-sourcing, gap & fill simulation
├── reconciliation_engine.py     # Trade-level math, portfolio cash conservation, anomaly detection
├── recovery_manager.py          # Cold-restart rehydration, event replay, incomplete order repair
└── reliability_scorecard.py     # 10-dimension evidence-based operational reliability evaluator
```

### Component Interaction Flow

```mermaid
flowchart TD
    SIG["V1 Signal Generated"] --> RG{"Risk Engine Preflight"}
    RG -->|Rejected| RR["Event: RISK_REJECTED"]
    RG -->|Approved| RA["Event: RISK_APPROVED"]
    RA --> OC["Event: PAPER_ORDER_CREATED"]
    OC --> SIM["Execution Realism Engine\n(Spread, Slippage, Impact, Liquidity Cap)"]
    SIM -->|Cap Exceeded| PF["Event: PAPER_ORDER_PARTIALLY_FILLED"]
    SIM -->|Normal Fill| OF["Event: PAPER_ORDER_FILLED"]
    PF --> PO["Event: POSITION_OPENED"]
    OF --> PO
    PO --> CE["Continuous Candle Evaluation (5m)\n(MAE/MFE, Gaps, Same-Bar Ambiguity)"]
    CE --> PU["Event: POSITION_UPDATED"]
    CE -->|Target / Stop / Cutoff Hit| ET["Event: EXIT_TRIGGERED"]
    ET --> PC["Event: POSITION_CLOSED"]
    PC --> REC["Trade Reconciliation Engine\n(7 Indian Statutory Items + Cash Audit)"]
    REC --> TR["Event: TRADE_RECONCILED"]
    TR --> ORS["Operational Reliability Scorecard (10 Dimensions)"]
    ORS --> DSH["Desktop Workspace & REST APIs\n(/api/paper/evidence)"]
```

---

## 3. Paper Trade Lifecycle Evidence (Phase 2)

The engine enforces a deterministic, 9-stage finite state machine:

1. `SIGNAL_GENERATED`: Strategy and ML model generate directional setup with entry, stop loss, and target levels.
2. `RISK_APPROVED` / `RISK_REJECTED`: Account-level preflight, news risk gates, daily loss limits, and circuit breakers evaluate setup eligibility.
3. `PAPER_ORDER_CREATED`: Simulated market/limit order intent created with requested price and initial quantity.
4. `PAPER_ORDER_FILLED` / `PAPER_ORDER_PARTIALLY_FILLED` / `PAPER_ORDER_REJECTED`: Order is executed against realistic liquidity constraints and market conditions.
5. `POSITION_OPENED`: Active position state initialized, recording fill price, initial statutory entry fees, and entry slippage.
6. `POSITION_UPDATED`: Sequential 5-minute market candles update Maximum Adverse Excursion (MAE) and Maximum Favorable Excursion (MFE).
7. `EXIT_TRIGGERED`: Authoritative trigger detected (TARGET, STOP_LOSS, SESSION_CLOSE at 15:15 IST, or GAP_EXECUTION).
8. `POSITION_CLOSED`: Position closed with actual exit execution price, restoring capital and locking realized returns.
9. `TRADE_RECONCILED`: Mathematical and regulatory reconciliation executed, producing immutable `TradeReconciliationRecord`.

### Audit Attributes Captured on Every Transition
Every lifecycle event recorded in `paper_lifecycle_events.jsonl` contains:
- `event_id`: Universally unique event identifier (`EVT-{symbol}-{uuid}`).
- `trade_id`: Unique trade lifecycle identifier (`PT-{symbol}-{timestamp}-{hash}`).
- `signal_id`: Upstream signal traceability identifier.
- `symbol` & `timeframe`: Trading instrument and candle resolution.
- `state`: Exact `PaperLifecycleState` enum value.
- `event_timestamp`: UTC timestamp of event creation.
- `source_timestamp`: Point-in-time market data or signal timestamp.
- `sequence_num`: Monotonically increasing event sequence counter.
- `price` & `quantity`: Execution or trigger price and share quantity.
- `decision_reason`: Detailed textual explanation of transition trigger.
- `risk_context`: Snapshot of active risk gates, daily loss limits, and circuit breaker status.
- `data_provenance`: Origin feed classification (`LIVE_5M_CANDLE_FEED`).
- `model_version` & `strategy_version`: Explicit version identifiers.
- `metadata`: Contextual indicators, barriers, and diagnostic data.

### Idempotency & Replay Protection
- Events are deduplicated by `event_id` in memory and on disk.
- Non-repeatable states (e.g. multiple `SIGNAL_GENERATED` or `POSITION_OPENED` for the same trade) are strictly blocked.
- State rehydration on process startup deduplicates replayed events without state corruption.

---

## 4. Execution Realism & Friction Modeling (Phase 3)

The engine rejects naive mid-quote fills and embeds institutional execution frictions:

### 4.1 Price Impact and Slippage
$$\text{Total Adverse Drag} = \frac{\text{Spread}}{2} + \text{Market Impact} + \text{Execution Slippage}$$
- **Bid/Ask Spread:** Default 2.0 bps (half-spread = 1.0 bps).
- **Market Impact:** Default 1.0 bps based on order notional.
- **Directional Slippage:** Default 5.0 bps per side (10.0 bps round trip).
- **Long Entry Fill Price:** $P_{\text{entry}} = P_{\text{req}} \times (1.0 + \text{Drag})$
- **Short Entry Fill Price:** $P_{\text{entry}} = P_{\text{req}} \times (1.0 - \text{Drag})$

### 4.2 Realistic Price Gaps
When a market candle opens beyond the stop loss (e.g., gap down below long stop loss):
- Naive simulators execute at the idealized stop loss price.
- **STOCK_BOT Reality:** The position executes at `candle.open`, absorbing realistic market gap slippage.

### 4.3 Conservative Same-Bar Ambiguity Policy
When a single 5-minute candle experiences high volatility such that both the target price and the stop-loss price are touched:
- The engine deterministically resolves to **`STOP_LOSS`** (`CONSERVATIVE_SAME_BAR_COLLISION`).
- It never assumes the favorable target fill occurred first.

### 4.4 Liquidity Caps & Partial Fills
- Configurable maximum order turnover cap (default: ₹1,000,000.00).
- Orders exceeding the cap execute up to the cap as `PAPER_ORDER_PARTIALLY_FILLED`, logging remaining shares as unfilled.

---

## 5. Trade & Portfolio Accounting Reconciliation (Phase 4)

For every completed trade, the engine recalculates 7 Indian statutory fee items and verifies portfolio-level cash conservation.

### 5.1 Statutory Fee Schedule (NSE Equity Intraday)
1. **Brokerage:** $0.03\%$ per executed leg, capped at ₹20.00 per order (₹40.00 max round trip).
2. **STT:** $0.025\%$ applied strictly to the **sell turnover only**.
3. **NSE Exchange Txn:** $0.00297\%$ applied to **total turnover**.
4. **SEBI Turnover Fee:** ₹10 per crore ($0.0001\%$) on **total turnover**.
5. **Stamp Duty:** $0.003\%$ applied strictly to the **buy turnover only**.
6. **GST:** $18\%$ applied to statutory service fees: $18\% \times (\text{Brokerage} + \text{Exchange Charges} + \text{SEBI Fee})$.
7. **Slippage Cost:** $5.0 \text{ bps}$ per executed turnover leg.

### 5.2 Portfolio Cash Conservation Equation
$$\text{Expected Cash} = \text{Initial Capital} + \sum_{i=1}^{N} \text{Net P&L}_i - \sum_{j=1}^{M} \left( P_{\text{fill}, j} \times Q_j + \text{Fees}_{\text{entry}, j} \right)$$
- If `|Reported Cash - Expected Cash| > ₹0.50`, the portfolio flags an accounting anomaly and immediately **fails closed** (`FAIL_CLOSED`).
- Prevents phantom capital, untracked fees, or silent cash leakage.

---

## 6. Evidence-Based Operational Reliability (Phase 5)

Operational health is evaluated across 10 empirical dimensions. An HTTP 200 response alone does not classify a component as healthy.

| # | Dimension | Category | Empirical Requirement | Evidence Source |
|---|---|---|---|---|
| 1 | **Market Data Freshness** | DATA_INGESTION | Candle age $\le 60\text{s}$, fresh quote telemetry | `cycles.jsonl:market.candle_age_seconds` |
| 2 | **Feed Continuity** | DATA_INGESTION | $\ge 98\%$ continuous 5m bar cycles, zero dropouts | `cycles.jsonl:feed_telemetry` |
| 3 | **Timestamp Integrity** | DATA_INGESTION | $100\%$ timezone-aware UTC ISO 8601 timestamps | `paper_lifecycle_events.jsonl:timestamps` |
| 4 | **Risk Preflight Success** | RISK_GOVERNANCE | Upstox account-level context pass rate | `upstox_risk_context.py:audit` |
| 5 | **Decision Pipeline Availability** | EXECUTION | $\ge 99\%$ clean loop cycles, 0 uncaught exceptions | `cycles.jsonl:status` |
| 6 | **Order Lifecycle Integrity** | EXECUTION | $100\%$ valid transitions, 0 orphan orders | `paper_lifecycle_events.jsonl:state_machine` |
| 7 | **Portfolio Reconciliation** | ACCOUNTING | Zero cash or statutory discrepancies | `paper_trade_reconciliations.json` |
| 8 | **Monitoring Coverage** | MONITORING | News Risk Gate, Circuit Breaker, Drawdown active | `desktop/read_models.py:monitoring` |
| 9 | **Journal Persistence** | STORAGE | Atomic disk writes verified without corruption | `.stock_bot_runtime/:fsync` |
| 10 | **Recovery After Restart** | RELIABILITY | Cold restart state rehydration verified | `recovery_manager.py:audit` |

---

## 7. Restart Recovery & Rehydration (Phase 6)

The `PaperRecoveryManager` guarantees safe process restarts:
1. Rehydrates active positions from `paper_positions.json`.
2. Rehydrates past events and advances sequence counters from `paper_lifecycle_events.jsonl`.
3. Detects incomplete order lifecycles (orders created but not filled before shutdown).
4. Detects orphan positions (positions without corresponding open events).
5. Automatically recalculates available cash by accounting for capital locked in open positions.
6. Re-runs portfolio reconciliation immediately upon cold startup.

---

## 8. Desktop Dashboard & REST API Integration (Phase 7)

Exposed via three dedicated REST API endpoints in `desktop/server.py`:
- `GET /api/paper/evidence`: Full evidence package (open/closed positions, lifecycle events, trade reconciliations, portfolio summary, 10-dimension scorecard, dataset manifest).
- `GET /api/paper/reconciliation`: Granular statutory accounting breakdown and discrepancy audit.
- `GET /api/paper/reliability`: Operational reliability scorecard with individual dimension telemetry.

Integrated into `desktop/index.html` under the **Paper Account** view:
- **Dataset Provenance Pills:** Visual tags separating Backtest, P3, Sealed P4, Paper, and Live Observation.
- **Operational Reliability Scorecard:** Live 10-dimension status table with empirical finding strings and sample sizes.
- **Financial Reconciliation Grid:** 9-box statutory cost schedule comparing Gross P&L to Net P&L.
- **Lifecycle Event Audit Stream:** Real-time table of recent state transitions with event IDs and decision contexts.

---

## 9. Automated Test Verification (Phase 8)

All 13 independent operational tests pass in [`tests/paper/test_paper_trading_evidence_engine.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/tests/paper/test_paper_trading_evidence_engine.py):
- Full 9-stage lifecycle progression verified.
- Idempotency & deduplication verified.
- Price gap execution at market open price verified.
- Conservative same-bar ambiguity resolution to STOP_LOSS verified.
- Partial fill turnover cap verified.
- 7 statutory Indian fees + slippage recalculated and reconciled.
- Cash conservation audit verified; discrepancy detection fails closed.
- Cold restart position rehydration and available cash restoration verified.
- 10-dimension operational reliability scorecard verified.
- Live broker execution lock environment invariant verified.
- Read models and REST API payload structures verified.

