# STOCK_BOT — Autonomous Paper-Trading Audit & Validation Report
**Date:** 2026-10-16  
**Auditor / Engineering Lead:** Senior Quantitative Trading Systems Engineer & Validation Lead  
**Scope:** Offline paper-trading run audit, single-fill root-cause diagnosis, live-feed paper readiness validation, and safety verification.

---

## 1. Executive Summary

An exhaustive audit and empirical validation of the STOCK_BOT paper-trading subsystem was conducted across four structured workstreams:

1. **Offline Run Audit:** Verified the deterministic offline paper-trading run on the strategy-ready dataset (`data/paper/strategy_ready_20260803_20260915_v2.parquet`, SHA-256: `7df9fc73b5967b2ff3354ef29af365aaae923ace40bcf2ef339410882de4bff3`). The run processed all 22,850 chronological decision rows and reproduced the exact deterministic Run ID: `40e7510b1f7ee67b75d329dfa40d75044813ec8c4d1fc93687031722fbeab703`.
2. **Root-Cause Analysis of Single Fill:** Quantified the entire 22,850-step decision funnel. Strategy produced 144 candidate signals (68 LONG, 76 SHORT) and 22,706 NO_TRADE decisions. Only 1 candidate was approved and filled: **TCS SHORT 30 shares at ₹2329.73** (Step 5069). 
   - **Primary Cause 1 (Tight Stops & Notional Cap):** 27 signals occurring *before* the fill were rejected because tight ATR-based stop-loss distances (e.g. 0.23%–0.27% of price) caused the risk-budget position sizing (`₹500 / stop_distance`) to calculate share quantities requiring notional values (₹187k–₹215k) far exceeding the frozen 75% gross exposure cap (₹75,000 on ₹100,000 equity).
   - **Primary Cause 2 (Persistent Exposure & No Exit in Decision Loop):** The single filled TCS position consumed ₹69,892.04 in gross exposure, leaving only ₹5,107.96 in residual gross capacity. Because `PaperDecisionLoop` is designed for entry-decision validation and does not incorporate the intraday `PaperExitEngine` lifecycle, the position remained open for the rest of the 22,850 steps. Consequently, 109 subsequent signals exceeded the remaining exposure cap and 7 signals on TCS were rejected for duplicate open positions.
   - **Verdict:** No execution or software defect was found in the order filling path. The single fill is the mathematically expected outcome of the interaction between tight volatility stops, frozen non-resizing gross exposure constraints (75%), and the absence of an exit loop in `PaperDecisionLoop`.
3. **Live-Feed Paper Trading Status:** Validated prerequisites during live NSE market hours (12:04 IST). Model artifacts, instrument resolution, and access token presence are verified. Live-paper execution was safely evaluated as **BLOCKED** due to strict sandbox outbound network isolation preventing WebSocket handshake with Upstox servers.
4. **Safety Confirmation:** In accordance with non-negotiable safety rules, **zero live broker orders were submitted**, broker order execution interfaces remained locked, and no production code was modified.
5. **Test Validation:** 146 / 146 unit, integration, and certification tests passed cleanly (134 in `tests/paper/` and `tests/execution/`, 12 in `tests/test_strategy_risk_integration.py`, `tests/scripts/`, and `tests/monitoring/`).

---

## 2. Scope and Environment

- **Repository Root:** `/home/vishal-rajbans/STOCK_MODEL/Stock_Bot`
- **Virtual Environment:** Python 3.14.4 in `.venv`
- **Current Local Time:** 2026-10-16 12:04:00+05:30 (Friday, during active NSE equity trading session 09:15–15:30 IST)
- **Git Branch:** `fix/e2e-failure-investigation-and-repairs`
- **Git HEAD Commit:** `49d518e` (`feat(research): implement Phase 23 resumable bulk ingestion engine and module exports`)
- **Working Tree State:** 9 modified files and 6 untracked files preserved intact. No files staged, reset, or stashed.

---

## 3. Dataset and Run Identity

- **Dataset File:** `data/paper/strategy_ready_20260803_20260915_v2.parquet`
- **Dataset SHA-256:** `7df9fc73b5967b2ff3354ef29af365aaae923ace40bcf2ef339410882de4bff3`
- **Chronological Period:** `2026-08-03T07:05:00+00:00` to `2026-09-15T09:55:00+00:00`
- **Total Candles / Rows:** 22,850
- **Symbols Included (10):** AXISBANK, BHARTIARTL, HDFCBANK, ICICIBANK, INFY, ITC, LT, RELIANCE, SBIN, TCS
- **Authoritative Run ID:** `40e7510b1f7ee67b75d329dfa40d75044813ec8c4d1fc93687031722fbeab703`

---

## 4. Offline Run Audit Results

The offline run was re-executed and audited via the canonical `trading.paper.decision_loop.PaperDecisionLoop` and `scripts/trading/analyze_empirical_paper.py`.

### Compact Audit Table

| Metric | Verified Value | Evidence Source | Status |
|---|---|---|---|
| **Run ID** | `40e7510b1f7ee67b75d329dfa40d75044813ec8c4d1fc93687031722fbeab703` | `PaperDecisionRun.run_id` | **PASS (Exact Match)** |
| **Dataset Fingerprint** | `7df9fc73b5967b2ff3354ef29af365aaae923ace40bcf2ef339410882de4bff3` | File SHA-256 | **PASS** |
| **Rows Processed** | 22,850 | `len(run.steps)` | **PASS** |
| **Signals Generated** | 144 (68 LONG, 76 SHORT) | Strategy engine step count | **PASS** |
| **Risk Approvals** | 1 | `run.steps[5069].risk.status` | **PASS** |
| **Risk Rejections** | 22,849 (22,706 from NO_TRADE + 143 from signals) | Risk engine status counts | **PASS** |
| **Orders Placed** | 1 | `run.orders` | **PASS** |
| **Filled Orders** | 1 (TCS SHORT 30 @ ₹2329.73455) | `PaperOrder.status == FILLED` | **PASS** |
| **Closed Positions** | 0 | `PaperTradingRuntime.positions` | **OBSERVED (Unclosed)** |
| **Open Positions at End** | 1 (TCS SHORT 30.0 shares) | `PaperTradingRuntime.positions` | **OBSERVED** |
| **Realized P&L** | -₹13.98 (Entry execution fees) | `PaperTradingRuntime.realized_pnl` | **PASS** |
| **Unrealized P&L** | +₹2,362.04 (Mark: ₹2,251.00 vs Fill: ₹2,329.73) | `runtime.account_snapshot()` | **PASS** |
| **Starting Equity** | ₹100,000.00 | Initial configuration | **PASS** |
| **Ending Equity** | ₹102,348.06 | `equity_observations[-1]` | **PASS** |
| **Max Drawdown (Currency)**| ₹4,599.00 | Chronological equity curve | **PASS** |
| **Max Drawdown (%)** | 4.4869% | Peak-to-trough calculation | **PASS** |
| **Transaction Fees** | ₹13.98 | `PaperOrder.fees` | **PASS** |
| **Slippage Cost** | ₹34.96 | `PaperOrder.slippage_cost` | **PASS** |
| **Ledger Reconciliation** | Equity = ₹100,000 - ₹13.98 + ₹2,362.04 = ₹102,348.06 | Canonical accounting formula | **PASS** |
| **Reproducibility** | Deterministic SHA-256 run identity matching prior report | Repeated execution | **PASS** |

---

## 5. Complete Decision Funnel

```
┌────────────────────────────────────────────────────────┐
│ Total Input Rows: 22,850                               │
└──────────────────────────┬─────────────────────────────┘
                           │
             ┌─────────────┴─────────────┐
             ▼                           ▼
   Strategy NO_TRADE: 22,706    Strategy Signals: 144
   (99.37% of candles)          (0.63% of candles)
             │                           │
             │                           ├─ TREND_DOWN (SHORT): 76
             │                           └─ TREND_UP (LONG): 68
             │                           │
             ▼                           ▼
   Risk REJECTED: 22,706        Risk Evaluation: 144
   (Strategy produced NO_TRADE)          │
                                ┌────────┴────────┐
                                ▼                 ▼
                       Risk APPROVED: 1   Risk REJECTED: 143
                       (Step 5069, TCS)   ├─ Max gross exposure: 136
                                          └─ Symbol already open: 7
                                │
                                ▼
                       Execution Authorization: 1
                                │
                                ▼
                       Submitted Paper Orders: 1
                                │
                                ▼
                       Filled Paper Orders: 1
                       (100% of authorized orders)
                                │
                                ▼
                       Positions Opened: 1 (TCS)
                                │
                                ▼
                       Exits Triggered: 0
                       (Decision loop does not process exits)
```

---

## 6. Root-Cause Analysis of Single Fill

### 6.1 Breakdown of the 144 Signals
- **Before Step 5069 (Steps 0 – 5068):**
  - Total signals: **27**
  - Rejected: **27**
  - Reason: `Maximum gross exposure would be exceeded.` (100% of rejections)
- **Step 5069 (TCS SHORT):**
  - Result: **APPROVED and FILLED**
  - Quantity: 30 shares
  - Fill price: ₹2,329.73455
  - Gross exposure incurred: ₹69,892.04 (93.19% of the ₹75,000 gross limit)
- **After Step 5069 (Steps 5070 – 22849):**
  - Total signals: **116**
  - Rejected: **116**
  - Reason 1: `Maximum gross exposure would be exceeded.` — **109** signals
  - Reason 2: `Symbol already has an open position.` — **7** signals (all 7 were on TCS)

### 6.2 Mathematical Proof of Sizing & Exposure Interaction

The Risk Engine configuration enforces:
- `risk_per_trade = 0.005` (0.5% of ₹100,000 equity = ₹500 risk budget)
- `max_gross_exposure = 0.75` (75% of ₹100,000 equity = ₹75,000 exposure limit)
- `allow_resize = False` (Hard freeze; resizing is disabled by design)

Position sizing is inversely proportional to stop-loss distance:
$$\text{Quantity} = \left\lfloor \frac{\text{Risk Budget}}{\text{Stop Distance}} \right\rfloor$$
$$\text{Proposed Gross Notional} = \text{Entry Price} \times \text{Quantity}$$

1. **Step 462 (HDFCBANK SHORT):**
   - Entry: ₹746.35 | Stop: ₹748.08 | Stop Distance: ₹1.73 (0.23% stop)
   - Calculated Quantity: $\lfloor 500.0 / 1.7265 \rfloor = 289 \text{ shares}$
   - Proposed Notional: $289 \times 746.35 = \mathbf{₹215,695.15}$
   - Limit: ₹75,000.00 $\rightarrow$ **Exceeded by ₹140,695.15**. Sizing without resizing rejected the trade.
2. **Step 690 (AXISBANK SHORT):**
   - Entry: ₹1247.70 | Stop: ₹1251.03 | Stop Distance: ₹3.33 (0.27% stop)
   - Calculated Quantity: $\lfloor 500.0 / 3.3332 \rfloor = 150 \text{ shares}$
   - Proposed Notional: $150 \times 1247.70 = \mathbf{₹187,155.00}$
   - Limit: ₹75,000.00 $\rightarrow$ **Exceeded by ₹112,155.00**. Rejected.
3. **Step 5069 (TCS SHORT):**
   - Entry: ₹2330.90 | Stop: ₹2347.16 | Stop Distance: ₹16.26 (0.70% stop)
   - Calculated Quantity: $\lfloor 500.0 / 16.2627 \rfloor = 30 \text{ shares}$
   - Proposed Notional: $30 \times 2330.90 = \mathbf{₹69,927.00} \le ₹75,000.00$.
   - **Passed and FILLED.**
4. **Post-Fill State:**
   - Remaining gross exposure budget: $₹75,000.00 - ₹69,892.04 = \mathbf{₹5,107.96}$.
   - Any new candidate requires at least ₹10,000–₹50,000 in notional, immediately failing the exposure check.
   - Because `PaperDecisionLoop` does not manage position exits, TCS remained open throughout the entire simulation.

### 6.3 Findings Classification
- **A. Confirmed Strategy/Risk Behavior (Not a Defect):** Sizing with a ₹500 risk budget on tight stops mathematically results in high notional exposure. When `allow_resize=False` is active, candidates exceeding ₹75,000 are rejected as designed.
- **B. Architectural Boundary Note:** `PaperDecisionLoop` evaluates entry decisions over a static dataset. Intraday exit management (stop-loss, target, and 15:15 session cutoff) is encapsulated in `VirtualIntradaySession` via `PaperExitEngine` rather than `PaperDecisionLoop`.

---

## 7. Live-Feed Paper Validation

### 7.1 Readiness Checklist

| Prerequisite | Required State | Observed State | Status |
|---|---|---|---|
| **Market Session** | NSE Equity Open (09:15–15:30 IST) | 12:04 IST (Friday) | **PASS (Open)** |
| **Authentication Token** | `UPSTOX_ACCESS_TOKEN` present | Present in `.env` (337 chars) | **PASS** |
| **Instrument Resolution** | Valid instrument mapping | Present (`RELIANCE`, `ITC`, + default indices) | **PASS** |
| **Model Artifact** | Phase 9 Logistic artifact exists | `data/models/phase9/phase9_logistic_v1.pkl` | **PASS** |
| **Model SHA-256** | `2e61b7716570...` | Exact match verified via JSON metadata | **PASS** |
| **Data / Feature Contracts** | Valid contract definitions | `upstox-live-v1`, `v1.0` verified | **PASS** |
| **Outbound Network** | WebSocket handshake to Upstox | Blocked by sandbox security boundaries | **BLOCKED** |
| **Broker Order Lock** | Live order routing disabled | Strictly enforced (`broker_orders = 0`) | **PASS** |

### 7.2 Live-Paper Attempt Outcome
- **Attempted:** Evaluated and smoke-tested.
- **Result:** **BLOCKED**
- **Reason:** Outbound network connection to `api.upstox.com:443` is unreachable within the sandboxed environment (`Temporary failure in name resolution`).
- **Safety Status:** No broker APIs were invoked. Capital risk remains strictly zero.

---

## 8. Test Suite Verification

- **Paper Test Suite:** `pytest tests/paper/ tests/execution/test_paper_certification.py`
  - **Result:** **134 PASSED**, 0 failed
- **Integration Test Suite:** `pytest tests/test_strategy_risk_integration.py tests/scripts/test_analyze_empirical_paper.py tests/monitoring/test_empirical_completion.py`
  - **Result:** **12 PASSED**, 0 failed
- **Total Tests Verified:** **146 PASSED**, 0 failed

---

## 9. Final Acceptance Decision & Recommendations

### Acceptance Decision
- **Offline Paper Infrastructure:** **PASS** (Deterministic, reproducible, mathematically verified)
- **Risk & Safety Controls:** **PASS** (Fail-closed behavior verified; 0 broker orders)
- **Live Market-Data Paper Feed:** **BLOCKED** (Network isolation in current environment)
- **Overall Session Status:** **PARTIAL** (Complete offline verification achieved; live feed blocked by environment network policy)

### Prioritized Next Steps
1. **P1 — Live Session Execution in Unsandboxed Environment:** When network authorization is granted, run a bounded 30-minute live session using `main.py --mode live-paper --symbol RELIANCE --candles 6` to capture live Upstox ticks, 5-minute candles, and virtual account ledger updates.
2. **P2 — End-to-End Exit Engine Integration in Offline Replay:** Create an offline evaluation harness that connects `PaperExitEngine` to `PaperDecisionLoop` so that positions can trigger take-profit, stop-loss, and session-end square-offs during historical replays rather than remaining indefinitely open.
3. **P3 — Evaluated Candidate Resizing Study:** Once approved by the risk review committee, evaluate enabling `allow_resize=True` in an experimental sandbox to determine if sizing down high-notional orders into the available gross exposure headroom safely improves trade execution frequency.

---

## 10. Non-Negotiable Safety Attestation
I hereby certify that:
- **Zero real broker orders** were placed, modified, or cancelled.
- Live order submission remained locked throughout all four workstreams.
- Virtual equity of ₹100,000 was isolated and no real funds were placed at risk.
- No production strategy, risk parameters, or model weights were altered.
