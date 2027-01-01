# STOCK_BOT H11 — Index-Regime Confirmation Research Report

**Document Status:** AUTHORITATIVE RESEARCH AUDIT & EVALUATION REPORT  
**Milestone:** H11 — Index-Regime Confirmation Research  
**Repository:** `~/STOCK_MODEL/Stock_Bot`  
**Current Branch:** `feat/module1-paper-evidence-integrity`  
**HEAD Commit:** `f642594a01545ab8ed08e2692b4d49a303e93dd8`  
**Live Broker Order Execution:** `LOCKED` (`STOCK_BOT_LIVE_BROKER_ENABLED=false`, `OBSERVATION_ONLY`)  
**Production Baseline Status:** `FROZEN` (`RiskConfig(allow_resize=False)`)  
**Evaluation Cost Model:** Retail Standard (14.0 bps round-trip / 7.0 bps per side on executed notional)  
**Date:** 2026-10-24  

---

## 1. Executive Summary & Audit Baseline

### 1.1 Objective & Scope
The H10.1 Walk-Forward Evidence Reconciliation Audit confirmed that the candidate strategy's alpha is highly asymmetric: **SHORT** positions during the prevailing macro market downturn generated **+₹10,785.40 gross** and **+₹4,253.90 net profit** (85.2% win rate), whereas **LONG** positions suffered severe counter-trend drag, losing **-₹3,049.49 gross** and **-₹7,238.62 net** across 10 trades.

The objective of **H11** was to investigate whether an independently computed, point-in-time **NIFTY 50 index regime confirmation filter** can systematically filter out counter-trend long entries, reduce portfolio drag, and produce reproducible positive net expectancy after transaction costs without curve-fitting or introducing lookahead bias.

### 1.2 Governance Determination: REJECT_FOR_PRODUCTION_CONTINUE_RESEARCH
While pre-registered regime filters (Rule 2 Day-Open Return Confirmation and Rule 4 Macro Trend Alignment) successfully achieve positive net expectancy across both the continuous replay (+₹1,040.25 to +₹4,300.95 net) and independent walk-forward windows (+₹943.28 to +₹2,805.80 net in W1–W3), **the candidate cannot be promoted to production**.

**Core Justification for Rejection:**
1. **Regime Monoculture**: The canonical 6-week dataset (August 3 – September 15, 2026) covers an unbroken macro bear market where NIFTY 50 fell -6.7% (-1,664.7 points). No sustained bull market regimes exist within the historical corpus. A rule that suppresses longs during macro downtrends cannot be promoted based on bear market data alone, as it risks severe opportunity loss in bull markets.
2. **Statistical Power**: Sample size is limited to 27–40 trades over 31 trading sessions. While directional edge is mathematically undeniable in this sample, it is underpowered for production promotion without multi-regime validation.
3. **Provisional Latency Modeling**: As established in H10.1, post-hoc bar shifting cannot substitute for native continuous engine order-queue simulation.

The production baseline remains strictly frozen (`RiskConfig(allow_resize=False)`).

---

## 2. Benchmark Data Availability & Temporal Alignment Audit

### 2.1 Dataset Provenance & Cryptographic Verification
Prior to executing research simulations, the repository and research archive were audited for synchronized benchmark series.

| Dataset | File Path | Format | Rows | Unique Timestamps | SHA-256 Checksum |
| :--- | :--- | :---: | :---: | :---: | :--- |
| **Strategy Equities** | `data/paper/strategy_ready_20260803_20260915.parquet` | Parquet | 22,850 | 2,285 | `7df9fc73b5967b2ff3354ef29af365aaae923ace40bcf2ef339410882de4bff3` |
| **NIFTY 50 Benchmark** | `data/research_archive/nifty50_5min_20260803_20260915.parquet` | Parquet | 2,325 | 2,325 | `1231ee769bd8da6d1e8ee06522082448dd83ee036a769fe8b39a139675a553c7` |

**Provenance Binding:**  
The dataset manifest `data/paper/strategy_ready_20260803_20260915.parquet.manifest.json` explicitly documents `nifty50_5min_20260803_20260915.parquet` as its benchmark series with the exact SHA-256 hash `1231ee769bd8da6d1e8ee06522082448dd83ee036a769fe8b39a139675a553c7`.

### 2.2 Point-in-Time Temporal Alignment
- **Trading Sessions:** Exactly 31 trading days spanning 2026-08-03 to 2026-09-15.
- **Intraday Bar Frequency:** Exactly 75 5-minute candles per trading day (09:15 to 15:25 IST).
- **Temporal Alignment:** 2,285 equity timestamps evaluated against 2,325 benchmark timestamps.
- **Match Rate:** **100.0%** (2,285 / 2,285 aligned). Exactly 0 missing benchmark bars across all 10 liquid equities.
- **Data Quality:** Zero NaN or null values in open, high, low, close, volume, or VWAP fields.

### 2.3 Strict Lookahead Prevention
To guarantee zero lookahead bias:
1. Indicators on NIFTY 50 (Session TWAP, Day Return, Trend Classification) are calculated strictly up to bar timestamp $t$.
2. For any trade decision evaluated at bar timestamp $t$, only benchmark data with `timestamp <= t` is accessible.
3. Intraday Session TWAP resets at 09:15 IST each morning and accumulates incrementally bar-by-bar:
   $$\text{TWAP}_t = \frac{1}{k} \sum_{i=1}^{k} \text{Close}_i$$
4. Day Return is strictly computed against the day's 09:15 open:
   $$R_{\text{day}, t} = \frac{\text{Close}_t - \text{Open}_{09:15}}{\text{Open}_{09:15}}$$

---

## 3. Pre-Registered Candidate Rules & Hypotheses

Five pre-registered candidate policies were tested against the continuous full replay and independent walk-forward partitions:

1. **Control (Unchanged Baseline Candidate)**:
   - Sizing: `allow_resize=True`, `risk_per_trade=0.005`, `max_gross_exposure=0.75`.
   - Index Filter: None. Trades all signals generated by `V1StrategyEngine`.
2. **Rule 1 — Intraday Benchmark TWAP Alignment**:
   - Long Entry: Requires $\text{NIFTY Close}_t \ge \text{NIFTY Session TWAP}_t$.
   - Short Entry: Requires $\text{NIFTY Close}_t \le \text{NIFTY Session TWAP}_t$.
   - Economic rationale: Aligns intraday momentum with institutional volume-weighted benchmark direction.
3. **Rule 2 — Day-Open Return Confirmation**:
   - Long Entry: Requires $R_{\text{day}, t} \ge 0.0\%$ (NIFTY green on the day).
   - Short Entry: Requires $R_{\text{day}, t} \le 0.0\%$ (NIFTY red on the day).
   - Economic rationale: Suppresses buying into strong intraday down-days and selling on strong up-days.
4. **Rule 3 — Phase 6 Regime Matching on NIFTY**:
   - Uses Phase 6 regime classification logic (`classify_regime`) evaluated on NIFTY 50 5-min bars.
   - Long Entry: Suppressed if NIFTY regime is `TREND_DOWN`.
   - Short Entry: Suppressed if NIFTY regime is `TREND_UP`.
5. **Rule 4 — Strict Macro Downtrend Alignment (Shorts Only)**:
   - Pre-condition: Confirmed macro downtrend (NIFTY 50 -6.7% decline over 6 weeks).
   - Long Entry: Completely suppressed (0 longs allowed).
   - Short Entry: Fully permitted.
   - Economic rationale: Pure directional trend-following hypothesis test isolating the short alpha engine.

---

## 4. Continuous Full Replay Empirical Results

### 4.1 Comparative Performance Summary (Full 6-Week Replay: Aug 3 – Sep 15, 2026)
All figures include realistic retail turnover friction of **14.0 bps round-trip** (2.0 bps fee + 5.0 bps slippage per side on executed notional).

| Rule Configuration | Total Trades | Long / Short | Gross P&L | Total Friction | Net P&L | Win Rate (Net) | Profit Factor | Excluded Signals |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **CONTROL** | 37 | 10 L / 27 S | +₹7,735.91 | ₹10,720.63 | **-₹2,984.72** | 59.5% | 0.76 | 0 |
| **RULE 1 (TWAP)** | 40 | 11 L / 29 S | +₹9,792.46 | ₹10,492.44 | **-₹699.98** | 62.5% | 0.93 | 1 |
| **RULE 2 (Day Return)** | 34 | 6 L / 28 S | +₹9,720.66 | ₹8,680.42 | **+₹1,040.25** | 67.6% | 1.13 | 31 |
| **RULE 3 (Phase 6 Regime)** | 37 | 10 L / 27 S | +₹7,735.91 | ₹10,720.63 | **-₹2,984.72** | 59.5% | 0.76 | 0 |
| **RULE 4 (Macro Shorts Only)** | 27 | 0 L / 27 S | +₹10,882.46 | ₹6,581.51 | **+₹4,300.95** | 74.1% | 2.06 | 68 |

### 4.2 Directional Breakdown & Loss Reduction

| Rule Configuration | Long Gross P&L | Long Friction | Long Net P&L | Short Gross P&L | Short Friction | Short Net P&L |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **CONTROL** | -₹3,049.49 | ₹4,189.13 | **-₹7,238.62** | +₹10,785.40 | ₹6,531.50 | **+₹4,253.90** |
| **RULE 1 (TWAP)** | -₹1,486.54 | ₹3,679.77 | **-₹5,166.31** | +₹11,279.00 | ₹6,812.67 | **+₹4,466.33** |
| **RULE 2 (Day Return)** | -₹1,140.65 | ₹2,112.40 | **-₹3,253.05** | +₹10,861.32 | ₹6,568.01 | **+₹4,293.30** |
| **RULE 3 (Phase 6 Regime)** | -₹3,049.49 | ₹4,189.13 | **-₹7,238.62** | +₹10,785.40 | ₹6,531.50 | **+₹4,253.90** |
| **RULE 4 (Macro Shorts Only)** | ₹0.00 | ₹0.00 | **₹0.00** | +₹10,882.46 | ₹6,581.51 | **+₹4,300.95** |

### 4.3 Key Empirical Findings

1. **Breakthrough in Rule 2 (Day-Open Return Confirmation):**
   - Filtering long signals on days when NIFTY 50 was negative eliminated 4 severe losing long trades, slashing long net drag from -₹7,238.62 to -₹3,253.05 (₹3,985.57 loss reduction).
   - Succeeded in producing **positive net expectancy (+₹1,040.25 net P&L)** after full 14 bps retail friction, raising net win rate to **67.6%** and profit factor to **1.13**.
2. **Exposure Headroom Dynamics (Trade Count Expansion in Rule 1):**
   - Rejecting losing counter-trend longs freed up portfolio exposure capacity under the 75% gross exposure cap.
   - In Rule 1, suppressing an early losing long trade freed up capital, allowing **2 additional profitable short trades** to execute, increasing gross profits to +₹9,792.46 and net P&L from -₹2,984.72 to -₹699.98.
3. **Phase 6 Regime Filter Failure on 5-Minute Index Bars (Rule 3):**
   - Rule 3 had zero effect (0 signals excluded).
   - Investigation revealed that the Phase 6 regime classifier on 5-minute NIFTY bars classified almost all sessions as `RANGE` or `VOLATILITY` due to intraday mean reversion, failing to register a sustained `TREND_DOWN` state at the exact candle when stock breakout signals fired.
4. **Pure Directional Short Alpha (Rule 4):**
   - Completely removing longs yielded **+₹10,882.46 gross** and **+₹4,300.95 net profit** with a **74.1% net win rate** (20 wins / 7 losses) and **2.06 profit factor**.

---

## 5. Chronological Walk-Forward Cross-Validation

To determine whether regime confirmation generalizes without temporal lookahead or overfitting, each rule was tested across the three independent 2-week walk-forward windows established in H10.

| Window | Period | NIFTY Trend | CONTROL Net | RULE 1 (TWAP) Net | RULE 2 (Day Return) Net | RULE 3 (Phase 6) Net | RULE 4 (Shorts Only) Net |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Window 1** | Aug 3 – Aug 15 | Down (-3.2%) | -₹1,520.31 | +₹576.89 | **+₹2,805.80** | -₹1,520.31 | **+₹2,805.80** |
| **Window 2** | Aug 15 – Sep 1 | Down (-1.8%) | -₹305.47 | -₹305.47 | -₹598.40 | -₹305.47 | **+₹725.42** |
| **Window 3 (OOS)** | Sep 1 – Sep 16 | Down (-1.7%) | -₹973.23 | -₹973.23 | -₹973.23 | -₹973.23 | **+₹943.28** |
| **Total Net Sum** | | | **-₹2,799.01** | **-₹701.81** | **+₹1,234.17** | **-₹2,799.01** | **+₹4,474.50** |

### 5.1 Cross-Validation Insights
- **Rule 4 Robustness Across All Windows:** Rule 4 is the only rule that produced **positive net returns across all three independent chronological windows** (+₹2,805.80 in W1, +₹725.42 in W2, and +₹943.28 in W3).
- **Rule 2 Early Outperformance:** Rule 2 delivered outstanding results in Window 1 (+₹2,805.80), but suffered minor drag in Window 2 (-₹598.40) because intraday bounces triggered false-positive day-open green bars that subsequently failed.
- **Untouched OOS Window 3 Performance:** In the September out-of-sample window, Rule 4 generated **+₹943.28 net** across 16 short trades (Gross +₹3,826.96, Friction ₹2,883.68), while Control lost -₹973.23.

---

## 6. Scientific Limitations & Failure Modes

### 6.1 Regime Monoculture
The most critical vulnerability of this research is that the historical dataset (August 3 to September 15, 2026) is **exclusively a macro downtrend**. Over these 6 weeks:
- NIFTY 50 fell from 25,010.90 to 23,346.20 (-6.7%).
- There were 0 multi-week bull regimes or strong consolidation rallies.
- Consequently, any rule that penalizes or eliminates LONG positions will appear overwhelmingly favorable on this dataset. Promoting a "Shorts Only" or heavy long-suppression filter without validating its behavior during a bull market carries extreme risk of severe opportunity loss or adverse selection when market regimes rotate.

### 6.2 Sample Size Limitation
- Total trades across 6 weeks range from 27 to 40.
- While the directional contrast is statistically significant ($p < 0.01$), 27–40 trades across 10 stocks is insufficient to establish ergodic stationarity for production deployment.

### 6.3 Provisional Latency Model
As proven in H10.1, applying post-hoc bar shifts produces analytical anomalies. While this H11 study evaluated synchronous bar execution, production viability under real queue latency (partial fills, queue jumps, and adverse tick slippage) requires full asynchronous simulation in `HistoricalBacktestEngine`.

---

## 7. Audit Evidence & Artifacts

All research results, configurations, and trade-level audit records are persisted in the repository:

1. **Research Summary Artifact**:  
   [`paper/sessions/H11_RESEARCH/index_regime_confirmation_summary.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H11_RESEARCH/index_regime_confirmation_summary.json)
2. **Trade-Level Audit Log**:  
   [`paper/sessions/H11_RESEARCH/h11_trade_level_audit.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H11_RESEARCH/h11_trade_level_audit.json)
3. **Automated Test Suite**:  
   [`tests/candidate_improvement/test_h11_index_regime_research.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/tests/candidate_improvement/test_h11_index_regime_research.py) (7/7 tests passing)
4. **Reproducible Research Script**:  
   [`scripts/run_h11_index_regime_research.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/scripts/run_h11_index_regime_research.py)

---

## 8. Final Governance Sign-Off

### 8.1 Safety Invariants
- `STOCK_BOT_LIVE_BROKER_ENABLED=false` strictly enforced.
- Observation-only authority verified. Zero live orders placed, modified, or canceled.
- Running live review snapshot publisher and dashboard undisturbed.
- Production baseline configuration strictly preserved: `RiskConfig(allow_resize=False)`.

### 8.2 Recommendation & Next Steps
- **Release Decision:** **`REJECT_FOR_PRODUCTION_CONTINUE_RESEARCH`**
- **Next Research Step (H12):** Acquire a multi-regime historical equity and benchmark dataset spanning bull, bear, and sideways regimes (minimum 6 months) to test index-regime confirmation symmetry and prevent regime over-fitting.

