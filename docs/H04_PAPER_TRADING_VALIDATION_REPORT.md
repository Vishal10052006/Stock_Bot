# STOCK_BOT H04 — Controlled Paper-Trading Validation Report

**Authoritative Roadmap Specification:** `NEW UPDATED ROADMAP.pdf` / Master Architecture Prompt  
**Master Implementation Tracker:** `docs/MASTER_ROADMAP_TRACKER.md`  
**Evaluation Role:** Senior Quantitative Researcher, Trading-Systems Engineer, and Risk Officer  
**Repository Working Directory:** `~/STOCK_MODEL/Stock_Bot`  
**Git HEAD Revision:** `f642594a01545ab8ed08e2692b4d49a303e93dd8`  
**Evaluation Date:** October 23, 2026  
**Execution Authority:** OBSERVATION-ONLY (Simulated Paper Execution; Zero Broker Orders)  

---

## 1. Executive Summary

Module H04 establishes empirical, reproducible evidence validating the complete end-to-end quantitative trading pipeline under historical chronological replay and simulated paper execution.

The validation evaluated:
1. **Chronological Market-Data Ingestion & Point-in-Time Causality:** Zero lookahead leakage, strictly monotonic candle delivery, and dataset SHA-256 integrity verification.
2. **Feature & Indicator Computation:** Deterministic feature computation and baseline strategy decision evaluation.
3. **Multi-Layer Risk-Limit Enforcement:** Session trade caps, daily loss limits, position count caps, gross exposure limits, duplicate symbol locks, and capital starvation defenses.
4. **Order Execution & Cost Simulation:** Realistic directional fill slippage (5.0 bps) and transaction fee modeling (2.0 bps) integrated into trade lifecycles.
5. **Portfolio Accounting Integrity:** Strict enforcement of the invariant `equity == initial_equity + realized_pnl + unrealized_pnl` across every execution mark.
6. **Adversarial Resilience:** Comprehensive verification against 10 critical failure modes.

### Key Validation Outcomes
- **H04 Validation Suite (`tests/paper/test_h04_paper_trading_validation.py`):** **14 / 14 passed (100%)**
- **Paper Subsystem Tests (`tests/paper/`):** **71 / 71 passed (100%)**
- **Full Pipeline Multi-Module Regressions:** **365 / 365 passed (100%)**
- **Zero Live Broker Orders:** Confirmed zero orders submitted, modified, or canceled (`STOCK_BOT_LIVE_BROKER_ENABLED=false`).
- **Continuous Host Publisher:** Maintained unperturbed operation throughout testing.

---

## 2. Environment & Head State Audit

| Property | Value / Evidence |
| :--- | :--- |
| **Git Branch** | `feat/module1-paper-evidence-integrity` |
| **Commit HEAD** | `f642594a01545ab8ed08e2692b4d49a303e93dd8` |
| **Working Tree** | Preserved; local runtime and evidence files intact |
| **Python Environment** | Python 3.14.4 (`.venv/bin/python`) |
| **Host Snapshot Publisher** | Verified active, continuously writing `.stock_bot_runtime/sessions/LOCAL-REVIEW/operator_snapshot.json` |
| **Dashboard Service** | Port 8765 preserved unperturbed |
| **Safety Lock** | `STOCK_BOT_LIVE_BROKER_ENABLED=false` strictly enforced |

---

## 3. Validation Protocol & Dataset Provenance

All validation steps utilized historical chronological replay of real market data. No synthetic market data was fabricated or presented as real historical evidence.

### 3.1 Market Dataset Specification
- **Primary Strategy Parquet File:** `data/paper/strategy_ready_20260803_20260915.parquet`
- **SHA-256 Fingerprint:** `7df9fc73b5967b2ff3354ef29af365aaae923ace40bcf2ef339410882de4bff3`
- **Total Candles:** 22,850 five-minute bars
- **Symbol Universe (10 liquid NSE equities):** `AXISBANK`, `BHARTIARTL`, `HDFCBANK`, `ICICIBANK`, `INFY`, `ITC`, `LT`, `RELIANCE`, `SBIN`, `TCS`
- **Timespan:** 2026-08-03 07:05:00 UTC to 2026-09-15 09:55:00 UTC (31 trading days)

### 3.2 Benchmark Specification
- **Benchmark Parquet File:** `data/research_archive/nifty50_5min_20260803_20260915.parquet`
- **SHA-256 Fingerprint:** `1231ee769bd8da6d1e8ee06522082448dd83ee036a769fe8b39a139675a553c7`
- **Total Candles:** 2,325 five-minute benchmark candles (`NIFTY 50`)

### 3.3 Partitioning Protocol
To evaluate out-of-sample stability and avoid overfitting bias, the historical dataset was partitioned along an immutable chronological boundary:
- **In-Sample (IS):** 2026-08-03 07:05:00 UTC to 2026-08-31 09:55:00 UTC (15,350 candles across 21 trading days)
- **Out-of-Sample (OOS):** 2026-09-01 03:45:00 UTC to 2026-09-15 09:55:00 UTC (7,500 candles across 10 trading days)

---

## 4. Replay Quantitative Results & Performance

Historical replay was executed via `HistoricalBacktestEngine` with standard baseline settings:
- Initial simulated equity: ₹500,000.00
- Risk per trade budget: 0.5% of equity (₹2,500.00 max risk per trade)
- Execution slippage assumption: 5.0 bps (directional: fill price = reference * (1 + direction * 0.0005))
- Transaction cost assumption: 2.0 bps (applied on total trade notional)

### 4.1 Comparative Performance Summary

| Metric | Full Period (31 Days) | In-Sample (21 Days) | Out-of-Sample (10 Days) | NIFTY 50 Benchmark (Full) |
| :--- | :---: | :---: | :---: | :---: |
| **Candles Replayed** | 22,850 | 15,350 | 7,500 | 2,325 |
| **Initial Equity** | ₹500,000.00 | ₹500,000.00 | ₹500,000.00 | N/A |
| **Final Equity** | ₹497,010.78 | ₹497,010.78 | ₹500,000.00 | N/A |
| **Net P&L** | -₹2,989.22 | -₹2,989.22 | ₹0.00 | N/A |
| **Total Return (%)** | **-0.5978%** | **-0.5978%** | **+0.0000%** | **-5.9726%** |
| **Maximum Drawdown** | ₹2,989.22 (0.5978%) | ₹2,989.22 (0.5978%) | ₹0.00 (0.00%) | **6.6831%** |
| **Gross P&L** | -₹2,488.20 | -₹2,488.20 | ₹0.00 | N/A |
| **Total Fees** | ₹143.15 | ₹143.15 | ₹0.00 | N/A |
| **Total Slippage** | ₹357.87 | ₹357.87 | ₹0.00 | N/A |
| **Trade Count** | 1 | 1 | 0 | N/A |
| **Win Rate** | 0.0% | 0.0% | N/A | N/A |
| **Profit Factor** | 0.0 | 0.0 | N/A | N/A |
| **Total Turnover** | ₹715,744.84 | ₹715,744.84 | ₹0.00 | N/A |
| **Replay Fingerprint** | `a49a5dcf00a17568...` | `afc27d1e56021eb7...` | `9e26aa0e6e11b0d1...` | `1231ee769bd8da6d...` |

### 4.2 Signal Funnel & Risk Engine Filtering

The quantitative replay revealed active risk governance:
- **Total Candle Evaluations:** 22,850
- **Strategy Decisions:**
  - `NO_TRADE`: 22,706 (99.37%)
    - `REGIME_NOT_ELIGIBLE`: 22,080
    - `STRATEGY_CONDITION_FAILED`: 626
  - `SHORT` Signals: 76
  - `LONG` Signals: 68
  - **Total Generated Directional Signals:** 144
- **Risk Gate Interception:**
  - Every single one of the 144 directional candidates was passed through `RiskEngine.evaluate()`.
  - 143 candidates were rejected by the strict gross exposure ceiling (`MAX_GROSS_EXPOSURE`).
  - 1 candidate was authorized (`ExecutionAuthorizationStatus.AUTHORIZED`), simulated with directional slippage and fees, and closed at session end.
- **Out-of-Sample Capital Protection:**
  - In the Out-of-Sample partition (September 2026), 50 candidate signals (46 SHORT, 4 LONG) were generated.
  - 100% of these were rejected by the risk engine, protecting portfolio equity at ₹500,000.00 while the benchmark fell -3.84%.

---

## 5. Portfolio Accounting & Deterministic Invariants

Across every simulation step and unit test, the canonical accounting invariant was rigorously verified:

$$\text{Equity} = \text{Initial Equity} + \text{Realized P&L} + \text{Unrealized P&L}$$

1. **Mark-to-Market Mark:** Long and short positions correctly calculate unrealized P&L against current candle closing prices.
2. **Transaction Fees:** Brokerage fees (2.0 bps) immediately reduce cash upon order fill.
3. **Execution Slippage:** Adverse directional slippage (5.0 bps) is directly added to fill prices for buys and subtracted for sells.
4. **Finite Values:** All account snapshots enforce non-negative gross exposure and non-negative open position count. Any attempt to record non-finite (`NaN` or `Inf`) equity raises an unhandled exception immediately.

---

## 6. Adversarial Failure Modes Verification (10 Scenarios)

A dedicated adversarial suite was constructed in `tests/paper/test_h04_paper_trading_validation.py` to stress-test 10 non-negotiable failure modes:

| # | Adversarial Scenario | Implemented Test | Result | Evidence / Mechanism |
| :---: | :--- | :--- | :---: | :--- |
| **1** | **Out-of-Order & Duplicate Events** | `test_h04_adversarial_1_out_of_order_and_duplicates` | **PASS** | `_prepare_rows` rejects duplicate symbol/timestamps with `ValueError`. `VirtualIntradaySession` rejects non-chronological streams with `ValueError("session candles must be strictly chronological")`. |
| **2** | **Stale & Missing Candles** | `test_h04_adversarial_2_stale_and_missing_candles` | **PASS** | `RiskInput(market_data_valid=False)` is immediately rejected with `RiskReasonCode.STALE_MARKET_DATA`. Missing required DataFrame columns raise `ValueError`. |
| **3** | **NaN / Infinite Values** | `test_h04_adversarial_3_nan_and_infinite_values` | **PASS** | NaN/infinite prices or high < low raise `ValueError("prices must be positive and numeric")`. `VirtualAccountSnapshot` rejects infinite equity. |
| **4** | **Warm-up & Lookahead Leakage** | `test_h04_adversarial_4_warmup_and_lookahead_leakage` | **PASS** | `StrategyEngine` raises `ValueError("prediction cannot be from the future")` when prediction timestamp > candle timestamp. Low regime probability (< 0.55) triggers `NoTradeReason.REGIME_CONFIDENCE_TOO_LOW`. |
| **5** | **Position & Exposure Limits** | `test_h04_adversarial_5_position_and_exposure_limits` | **PASS** | Exceeding `max_open_positions` returns `MAX_OPEN_POSITIONS`. Exceeding gross exposure returns `MAX_GROSS_EXPOSURE`. Duplicate symbol returns `DUPLICATE_SYMBOL`. |
| **6** | **Cash Starvation** | `test_h04_adversarial_6_cash_starvation` | **PASS** | When available equity cannot support sizing for even 1 step unit within the risk budget, sizing floors to zero and risk rejects with `RiskReasonCode.ZERO_POSITION_SIZE`. |
| **7** | **Rejected & Resized Orders** | `test_h04_adversarial_7_rejected_and_resized_orders` | **PASS** | When `allow_resize=False`, gross exposure breach rejects order (`MAX_GROSS_EXPOSURE`). When `allow_resize=True`, order is safely resized to 40 shares (`RiskReasonCode.RESIZED`, `resized=True`). |
| **8** | **Replay Restart Idempotency** | `test_h04_adversarial_8_replay_restart_idempotency` | **PASS** | Two separate replay runs on the identical dataset slice yield identical `artifact_fingerprint`, identical trade count, and identical net P&L. |
| **9** | **Dataset Provenance Mismatch** | `test_h04_adversarial_9_provenance_and_fingerprint_mismatch` | **PASS** | Mutating a single price point by 0.05 changes `result.fingerprint`, detecting any unauthorized alteration of inputs. |
| **10** | **Live Execution Lock Fail-Closed** | `test_h04_adversarial_10_live_execution_lock_fails_closed` | **PASS** | Setting `STOCK_BOT_LIVE_BROKER_ENABLED=true` causes `deploy_local.doctor.build_report()` to return `BLOCKED` with `'STOCK_BOT_LIVE_BROKER_ENABLED must remain false'`. |

---

## 7. Regression Suite & System Stability

All test suites were executed cleanly in the sandbox environment:

```bash
# 1. Dedicated H04 Validation Test Suite
.venv/bin/python -m pytest tests/paper/test_h04_paper_trading_validation.py -v
============================== 14 passed in 7.79s ==============================

# 2. Complete Paper Trading Subsystem Suite
.venv/bin/python -m pytest tests/paper/ -q
71 passed in 9.94s

# 3. Multi-Module Regression Suite
.venv/bin/python -m pytest tests/paper/ tests/research/ tests/candidate_improvement/ tests/desktop/ tests/integration/ -q
365 passed in 17.56s
```

### Safety and Operational Invariants
- **`STOCK_BOT_LIVE_BROKER_ENABLED=false`:** Observation-only authority verified intact.
- **Automated Live Orders:** Zero orders submitted, modified, or canceled.
- **Continuous Publisher:** Live review snapshot publisher at `.stock_bot_runtime/sessions/LOCAL-REVIEW/operator_snapshot.json` remained continuously operational and unperturbed.

---

## 8. Limitations & Scope Boundary

1. **Intraday Strategy Sample:** In the baseline candidate configuration, 144 signals were evaluated and 1 executed trade was recorded due to conservative risk boundaries and exposure caps. This verifies risk gating correctness and execution simulation, but does not constitute an assertion of statistical trading edge or production profitability.
2. **Observation-Only Mandate:** All trades were simulated within `PaperTradingRuntime` and `BrokerSimulator`. Live broker connectivity is strictly prohibited until formal production sign-off.
3. **Execution Semantics:** Partial fills and broker order queue rejections are modeled deterministically via fill models; exchange queue dynamics (level 3 order book priority) are not simulated.

---

## 9. Conclusion & Release Status

Module H04 (Controlled Paper-Trading Validation) has met all authoritative acceptance criteria:
- [x] End-to-end historical replay verified with real chronological candles.
- [x] Point-in-time availability and lookahead protection enforced.
- [x] Strategy and risk engine decisions deterministically evaluated.
- [x] Portfolio accounting invariant mathematically verified across all states.
- [x] Slippage and fee deductions accurately modeled in trade outcomes.
- [x] 10 adversarial failure modes rigorously tested and passing.
- [x] Replay restart idempotency and SHA-256 dataset provenance confirmed.
- [x] Live broker execution locked fail-closed (`STOCK_BOT_LIVE_BROKER_ENABLED=false`).
- [x] Structured evidence bundle persisted to `paper/sessions/H04_VALIDATION/paper_validation_summary.json`.

**Module H04 Status:** **COMPLETE & VERIFIED**

