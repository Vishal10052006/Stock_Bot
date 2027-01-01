# STOCK_BOT H12 — Cross-Regime Validation & Candidate Qualification Report

**Document Status:** AUTHORITATIVE RESEARCH AUDIT & DATA ACQUISITION SPECIFICATION  
**Milestone:** H12 — Cross-Regime Validation & Candidate Qualification  
**Repository:** `~/STOCK_MODEL/Stock_Bot`  
**Current Branch:** `feat/module1-paper-evidence-integrity`  
**HEAD Commit:** `f642594a01545ab8ed08e2692b4d49a303e93dd8`  
**Live Broker Order Execution:** `LOCKED` (`STOCK_BOT_LIVE_BROKER_ENABLED=false`, `OBSERVATION_ONLY`)  
**Production Baseline Status:** `FROZEN` (`RiskConfig(allow_resize=False)`)  
**Evaluation Cost Model:** Retail Standard (14.0 bps round-trip / 7.0 bps per side on executed notional)  
**Date:** 2026-10-24  

---

## 1. Executive Summary & Audit Baseline

### 1.1 Objective & Governance Scope
In milestone **H11**, pre-registered index-regime confirmation rules (Rule 2 Day-Open Return Confirmation and Rule 4 Macro Shorts Only) demonstrated positive net expectancy (+₹1,040.25 to +₹4,300.95 net profit) after full retail transaction friction of 14.0 bps.

The objective of milestone **H12** was to determine whether these candidate rules generalize across independent market regimes (bullish, sideways, high-volatility) outside the August 3 – September 15, 2026 bearish sample, while resolving the accounting deltas between continuous full replays and independent walk-forward window totals.

### 1.2 Formal Governance Determination: BLOCKED_FOR_PRODUCTION_REQUIRE_DATA_ACQUISITION
The research qualification protocol mandates that **no trading candidate can be promoted to production based on a single market regime**.

1. **Historical Data Independence Audit**: An exhaustive inventory of all data stores across the repository confirmed that **ZERO independent 5-minute equity and benchmark datasets exist** outside the August 3 – September 15, 2026 corpus.
2. **Refusal to Fabricate**: In strict compliance with quantitative research ethics, the team **refused to manufacture synthetic prices** or describe repeated re-slices of the same 6-week bear market as independent cross-regime validation.
3. **Exploratory Status of Long-Suppression**: Rule 4 (Macro Shorts Only) is formally classified as **EXPLORATORY**. In an unbroken macro downtrend (-6.7% NIFTY drop), suppressing counter-trend longs is tautologically profitable; however, deploying long suppression in a sustained bull market carries severe risk of catastrophic opportunity loss.
4. **Frozen Production Baseline**: The production baseline remains strictly frozen in production (`RiskConfig(allow_resize=False)`).

---

## 2. Comprehensive Historical Data Inventory & Regime Monoculture Audit

### 2.1 Complete Inventory of Available Datasets

| Dataset Path | File Format | Total Rows | Columns | Unique Decision Bars | Timeframe | SHA-256 Checksum | Temporal Range (UTC) | Independent of H11? | Regime Coverage |
| :--- | :---: | :---: | :---: | :---: | :---: | :--- | :---: | :---: | :--- |
| `data/paper/strategy_ready_20260803_20260915.parquet` | Parquet | 22,850 | 16 | 2,285 | 5-Minute | `7df9fc73b5967b2ff3354ef29af365aaae923ace40bcf2ef339410882de4bff3` | 2026-08-03 to 2026-09-15 | **NO** | Bearish Only (-6.7% NIFTY) |
| `data/paper/strategy_ready_20260803_20260915_v2.parquet` | Parquet | 22,850 | 16 | 2,285 | 5-Minute | `7df9fc73b5967b2ff3354ef29af365aaae923ace40bcf2ef339410882de4bff3` | 2026-08-03 to 2026-09-15 | **NO** | Identical Byte Clone |
| `data/research_archive/research_ohlcv_validation.parquet` | Parquet | 23,250 | 7 | 2,325 | 5-Minute | `6a8eb54ead3ef8aaa49846114dbcd1b99bd98deebac7bba58851b6853aeb614e` | 2026-08-03 to 2026-09-15 | **NO** | Raw Source Corpus (Bearish) |
| `data/research_archive/nifty50_5min_20260803_20260915.parquet` | Parquet | 2,325 | 7 | 2,325 | 5-Minute | `1231ee769bd8da6d1e8ee06522082448dd83ee036a769fe8b39a139675a553c7` | 2026-08-03 to 2026-09-15 | **NO** | Benchmark Corpus (Bearish) |

### 2.2 Non-Candidate Data Audited & Excluded
1. **Phase 9 ML Feature Tables (`data/research/phase9_dataset_*.parquet`):**
   - Contain tabular feature sets (`rsi_14`, `macd_histogram`, `price_ema_9_distance_pct`) designed for multi-day return forecasting models.
   - Do not contain 5-minute intraday OHLCV bars, nor synchronized 5-minute NIFTY 50 candles. Cannot be executed in `HistoricalBacktestEngine` or `V1StrategyEngine`.
2. **Lake Daily Bhavcopy Files (`data/lake/normalized/daily/*.parquet`):**
   - Contain End-of-Day (EOD) daily prices from 2016 through 2026.
   - Daily bars cannot evaluate an intraday 5-minute strategy that relies on 15-minute indicators, 5-minute breakouts, and session-time intraday TWAP.
   - Lack synchronized intraday 5-minute NIFTY benchmark data.

### 2.3 Scientific Blocker Identification
The quantitative audit establishes that **100% of available 5-minute intraday data is restricted to the exact same 31 trading sessions** (Aug 3 – Sep 15, 2026). Over this period, the NIFTY 50 dropped from 25,010.90 to 23,346.20 (-1,664.7 points / -6.7%). 

Zero independent 5-minute data exists covering:
- Sustained Bull Regimes (multi-week uptrends).
- Sideways Consolidation Regimes (range-bound chop).
- High-Volatility Macro Shock Regimes.

Consequently, **cross-regime empirical backtesting cannot proceed until new historical data is ingested**.

---

## 3. Deep Causal Accounting Reconciliation of H11

The H11 report documented subtle differences between continuous full replay and the sum of independent walk-forward windows. Below is the exact trade-level causal reconciliation:

### 3.1 Rule 2 (Day-Open Return Confirmation) Reconciliation
- **Continuous Full Replay Net P&L:** **+₹1,040.25** (34 trades)
- **Sum of Independent Windows Net P&L:** **+₹1,234.17** (34 trades)
- **Net Discrepancy:** **+₹193.92**

#### Trade Set Decomposition
- **Common Trades (20 trades):** 11 trades had slight P&L differences (totaling +₹18.74) due to tiny quantity adjustments from cash balance differences.
- **Trades ONLY in Continuous Full Replay (6 trades, net sum +₹8.88):**
  1. `AXISBANK` (2026-09-01 08:05): Short, Qty 1 share, Net +₹1.93.
  2. `HDFCBANK` (2026-09-09 09:35): Short, Qty 1 share, Net +₹1.50.
  3. `HDFCBANK` (2026-09-15 08:45): Short, Qty 1 share, Net -₹2.75.
  4. `ITC` (2026-09-15 05:20): Short, Qty 2 shares, Net -₹1.03.
  5. `ITC` (2026-09-15 08:55): Short, Qty 2 shares, Net +₹2.88.
  6. `SBIN` (2026-09-01 07:40): Short, Qty 1 share, Net +₹6.35.
- **Trades ONLY in Independent Windows (6 trades, net sum +₹184.06):**
  1. `AXISBANK` (2026-09-01 08:10) [W3]: Short, **Qty 147 shares**, Net **+₹181.22**!
  2. `ICICIBANK` (2026-09-01 08:20) [W3]: Short, Qty 1 share, Net -₹1.40.
  3. `ITC` (2026-08-25 09:15) [W2]: Long, Qty 2 shares, Net +₹1.94.
  4. `ITC` (2026-09-15 08:45) [W3]: Short, Qty 2 shares, Net -₹0.43.
  5. `SBIN` (2026-09-01 07:45) [W3]: Short, Qty 1 share, Net +₹1.84.
  6. `SBIN` (2026-09-09 09:30) [W3]: Short, Qty 3 shares, Net +₹0.89.

#### Causal Driver
On **2026-09-01 at 08:05–08:10 IST**:
- In the **Continuous Full Replay**, open positions carried over from late August tied up exposure under the 75% gross exposure cap. When `AXISBANK` short fired at 08:05, remaining exposure capacity permitted only **1 share**, realizing **+₹1.93**.
- In **Window 3**, the backtest started cold on 2026-09-01 with an empty portfolio and 100% free cash. At 08:10, `AXISBANK` short was allocated **147 shares**, realizing **+₹181.22**.
- This single exposure-cap boundary interaction accounts for **+₹179.29 of the +₹193.92 total delta**.

---

### 3.2 Rule 4 (Macro Trend Shorts Only) Reconciliation
- **Continuous Full Replay Net P&L:** **+₹4,300.95** (27 trades)
- **Sum of Independent Windows Net P&L:** **+₹4,474.50** (28 trades)
- **Net Discrepancy:** **+₹173.55**

#### Trade Set Decomposition
- **Common Trades (17 trades):** 6 trades had minor sizing differences totaling +₹6.95.
- **Trades ONLY in Continuous Full Replay (3 trades, net sum +₹15.53):**
  1. `AXISBANK` (2026-09-01 08:05): Short, Qty 1 share, Net +₹1.93.
  2. `SBIN` (2026-09-01 07:40): Short, Qty 2 shares, Net +₹12.71.
  3. `SBIN` (2026-09-09 09:30): Short, Qty 3 shares, Net +₹0.89.
- **Trades ONLY in Independent Windows (5 trades, net sum +₹182.13):**
  1. `AXISBANK` (2026-09-01 08:10) [W3]: Short, **Qty 147 shares**, Net **+₹181.22**!
  2. `HDFCBANK` (2026-09-09 09:35) [W3]: Short, Qty 1 share, Net +₹1.50.
  3. `ICICIBANK` (2026-09-01 08:20) [W3]: Short, Qty 1 share, Net -₹1.40.
  4. `ITC` (2026-09-15 05:20) [W3]: Short, Qty 2 shares, Net -₹1.03.
  5. `SBIN` (2026-09-01 07:45) [W3]: Short, Qty 1 share, Net +₹1.84.

#### Causal Driver
- Delta between Window-only (+₹182.13) and Full-only (+₹15.53) trades = **+₹166.60**.
- Adding the common trade sizing adjustments (+₹6.95) yields **+₹173.55** down to the rupee.
- Identical cause: Window 3 cold start at 2026-09-01 eliminated carried position exposure, allowing full sizing on the highly profitable `AXISBANK` short trade (+₹181.22 vs +₹1.93).

**Conclusion:** Both H11 deltas are 100% mathematically resolved. They are not calculation defects, but legitimate stateful consequences of capital carryover under the 75% gross exposure cap.

---

## 4. Frozen Research Hypotheses & Status Classification

| Hypothesis | Configuration & Rules | Origin & Fingerprint | Status Classification | Promotion Recommendation |
| :--- | :--- | :--- | :---: | :---: |
| **Control** | `allow_resize=True`, `max_gross_exposure=0.75`, `risk_per_trade=0.005`, zero index filter. | H10 Continuous Candidate Baseline | FROZEN CANDIDATE | **REJECT** (Net -₹2,984.72 after retail friction) |
| **Rule 2** | Pre-conditions on NIFTY 50: Long requires $R_{\text{day}, t} \ge 0\%$, Short requires $R_{\text{day}, t} \le 0\%$. | H11 Pre-registered Rule 2 | PRE-REGISTERED (Bearish Qualified) | **HOLD FOR DATA** (Positive in bear, unverified in bull/sideways) |
| **Rule 4** | Complete suppression of LONG signals during macro market downtrends. | H11 Pre-registered Rule 4 | **EXPLORATORY** (Regime-Biased) | **REJECT FOR PRODUCTION** (Severe risk of opportunity loss in bull regimes) |

---

## 5. Production Data Acquisition Specification

To resolve the data blocker and enable rigorous cross-regime validation, the following historical dataset must be acquired and certified:

### 5.1 Universe Specification
- **Benchmark Series:** NIFTY 50 Index (NSE cash index or frontline continuous futures).
- **Target Equities Roster (Top 10 Liquid NSE Equities):**
  `AXISBANK`, `BHARTIARTL`, `HDFCBANK`, `ICICIBANK`, `INFY`, `ITC`, `LT`, `RELIANCE`, `SBIN`, `TCS`.
- **Inclusion Criteria:** Average Daily Turnover > ₹500 Cr; constituent of NIFTY 50 throughout the entire sample window.

### 5.2 Temporal Span & Regime Coverage Requirements
- **Minimum Duration:** 6 calendar months (minimum 120 trading sessions).
- **Recommended Duration:** 12 calendar months (minimum 250 trading sessions, e.g. 2025-10-01 to 2026-09-30).
- **Required Market Regimes:**
  1. **Bull Market (Sustained Trend Up):** NIFTY 50 advance > +5.0% over 4+ weeks. Goal: Evaluate whether long entries generate positive net expectancy and measure opportunity loss if longs are suppressed.
  2. **Bear Market (Sustained Trend Down):** NIFTY 50 decline > -5.0% over 4+ weeks. Goal: Verify short alpha engine reproducibility across distinct bear market regimes.
  3. **Sideways Consolidation (Mean-Reverting Range):** NIFTY 50 oscillating within a $\pm 2.5\%$ band for 3+ weeks. Goal: Stress test false breakout rates and turnover drag.
  4. **High Volatility (Macro Event Shocks):** Annualized NIFTY volatility > 25% or intraday range > 2.0%. Goal: Stress test stop-loss slippage and risk-gate circuit breakers.

### 5.3 Data Schema & Quality Standards
- **Candle Frequency:** Strictly 5-minute OHLCV candles (09:15 to 15:30 IST; 75 bars per regular session).
- **Required Fields:** `timestamp`, `symbol`, `open`, `high`, `low`, `close`, `volume`, `vwap`.
- **Adjustments:** Split and bonus corporate actions fully adjusted; cash dividends tracked in separate corporate actions ledger.
- **Benchmark Synchronization:** 100.0% timestamp alignment between equity candles and NIFTY 50 candles (0 missing bars).
- **Integrity Protocol:** Cryptographic SHA-256 manifest and provenance ledger generated upon ingest; immutable Parquet format.

---

## 6. Audit Evidence & Artifacts

All research results, configurations, and reconciliation ledgers are persisted in the repository:

1. **Dataset Inventory Artifact:**  
   [`paper/sessions/H12_RESEARCH/h12_cross_regime_inventory.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H12_RESEARCH/h12_cross_regime_inventory.json)
2. **Causal Accounting Reconciliation Artifact:**  
   [`paper/sessions/H12_RESEARCH/h12_h11_reconciliation_audit.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H12_RESEARCH/h12_h11_reconciliation_audit.json)
3. **Data Acquisition Specification:**  
   [`paper/sessions/H12_RESEARCH/h12_data_acquisition_spec.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H12_RESEARCH/h12_data_acquisition_spec.json)
4. **Reproducible Audit Script:**  
   [`scripts/run_h12_cross_regime_audit.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/scripts/run_h12_cross_regime_audit.py)
5. **Automated Test Suite:**  
   [`tests/candidate_improvement/test_h12_cross_regime_validation.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/tests/candidate_improvement/test_h12_cross_regime_validation.py) (7/7 passed; **59/59 candidate improvement regression tests passing** across H06–H12).

---

## 7. Operational Safety & Final Governance Sign-Off

### 7.1 Safety Invariants
- `STOCK_BOT_LIVE_BROKER_ENABLED=false` strictly locked.
- Observation-only authority maintained. Zero broker orders submitted, modified, or canceled.
- Active background snapshot publisher and desktop dashboard undisturbed.
- Production baseline configuration strictly preserved: `RiskConfig(allow_resize=False)`.

### 7.2 Final Decision
- **Determination:** **`BLOCKED_FOR_PRODUCTION_REQUIRE_DATA_ACQUISITION`**
- **Action Required:** Ingest independent multi-regime 5-minute dataset adhering to `h12_data_acquisition_spec.json` before executing candidate qualification in H13.

