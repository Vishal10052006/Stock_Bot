# STOCK_BOT — Expanding-Window Walk-Forward Validation Specification

**Version:** 1.0.0  
**Status:** AUTHORITATIVE SPECIFICATION  
**Target Environment:** Research, Backtesting, and Out-of-Sample Performance Verification  
**Primary Dataset:** `paper/sessions/H18_RESEARCH/h18_strategy_ready_p1_p2_p3.parquet` (165,350 bars, 221 trading days, 10 symbols)  

---

## 1. Overview & Core Philosophy

The primary failure mode of historical quantitative trading models is **in-sample overfitting, probability compression, and temporal leakage** caused by repeatedly optimizing strategies against a static holdout set. 

This specification establishes an expanding-window walk-forward validation framework designed to evaluate trading models under realistic market conditions:
- **Strict Causality:** No future information or cross-symbol leakage.
- **Five-Partition Topology:** Separate windows for model learning, capacity selection, probability calibration, trading policy thresholding, and untouched evaluation.
- **Label Horizon Purging & Embargo:** Multi-day embargos eliminating overlapping-label contamination.
- **Authoritative Accounting:** Complete decoupling of gross market returns from execution friction (slippage, fees, taxes).

---

## 2. Partition Topology & Fold Architecture

Every walk-forward fold consists of **five strictly chronological partitions**:

```
+-----------------------------------------------------------------------------------------------------------------------+
| FOLD TOPOLOGY                                                                                                         |
+-----------------------------------------------------------------------------------------------------------------------+
| [ PARTITION 1: TRAIN ]                                                                                                |
|   - Purpose: Model fitting & base parameter estimation.                                                               |
|   - Window: Expanding from 40 days initial, adding +25 days per fold.                                                 |
|                                                                                                                       |
| -- [ EMBARGO: 1 Trading Day (75 five-minute bars) ] ----------------------------------------------------------------- |
|                                                                                                                       |
| [ PARTITION 2: MODEL SELECTION VALIDATION ]                                                                           |
|   - Purpose: Hyperparameter tuning (L1/L2 regularization, tree depth, learning rate).                                 |
|   - Window: 10 trading days.                                                                                          |
|                                                                                                                       |
| -- [ EMBARGO: 1 Trading Day (75 five-minute bars) ] ----------------------------------------------------------------- |
|                                                                                                                       |
| [ PARTITION 3: PROBABILITY CALIBRATION ]                                                                              |
|   - Purpose: Joint multiclass temperature scaling optimization (learned T > 0).                                       |
|   - Window: 10 trading days.                                                                                          |
|                                                                                                                       |
| -- [ EMBARGO: 1 Trading Day (75 five-minute bars) ] ----------------------------------------------------------------- |
|                                                                                                                       |
| [ PARTITION 4: TRADING POLICY VALIDATION ]                                                                            |
|   - Purpose: Decision threshold selection (confidence cutoff, margin delta, regime filter tuning).                     |
|   - Window: 10 trading days.                                                                                          |
|                                                                                                                       |
| -- [ EMBARGO: 1 Trading Day (75 five-minute bars) ] ----------------------------------------------------------------- |
|                                                                                                                       |
| [ PARTITION 5: UNTOUCHED OUT-OF-SAMPLE EVALUATION ]                                                                   |
|   - Purpose: True out-of-sample performance measurement. Evaluated strictly once. Zero parameter tuning.              |
|   - Window: 15–16 trading days (approx. 12,000 bars across 10 stocks).                                                |
+-----------------------------------------------------------------------------------------------------------------------+
```

---

## 3. Purging and Embargo Mathematics

### 3.1 Label Horizon Purging
- **Forward Label Horizon:** $H = 60\text{ minutes}$ (12 five-minute bars).
- Any sample generated at timestamp $t_i$ utilizes future price path up to $t_i + H$.
- If a partition boundary occurs at timestamp $T_{\text{split}}$, all samples whose label evaluation window overlaps $T_{\text{split}}$ must be purged:
  $$\text{Purged Samples} = \{ i \mid t_i \le T_{\text{split}} < t_i + H \}$$

### 3.2 Conservative Multi-Day Embargo
- To protect against cross-symbol synchronous lookahead and post-market overnight information carryover, a **conservative embargo of 1 full trading day (75 bars)** is enforced between every partition.
- Given that $E = 75\text{ bars} \gg H = 12\text{ bars}$, the probability of forward-label leakage is mathematically zero:
  $$\text{Leakage Probability} = 0.000000$$

---

## 4. Expanding-Window Schedule (221 Trading Days)

The 221 available trading days (October 2025 – September 2026) are scheduled into five sequential expanding folds:

| Fold | Expanding Train (Days) | Val (Days) | Cal (Days) | Policy (Days) | OOS Test (Days) | OOS Calendar Range |
|---|---|---|---|---|---|---|
| **Fold 1** | Days 0–40 (41 days) | Days 42–51 (10 days) | Days 53–62 (10 days) | Days 64–73 (10 days) | Days 75–90 (16 days) | 2026-02-10 to 2026-03-04 |
| **Fold 2** | Days 0–65 (66 days) | Days 67–76 (10 days) | Days 78–87 (10 days) | Days 89–98 (10 days) | Days 100–115 (16 days) | 2026-03-18 to 2026-04-13 |
| **Fold 3** | Days 0–90 (91 days) | Days 92–101 (10 days) | Days 103–112 (10 days) | Days 114–123 (10 days) | Days 125–140 (16 days) | 2026-04-28 to 2026-05-20 |
| **Fold 4** | Days 0–115 (116 days) | Days 117–126 (10 days) | Days 128–137 (10 days) | Days 139–148 (10 days) | Days 150–165 (16 days) | 2026-06-04 to 2026-06-25 |
| **Fold 5** | Days 0–140 (141 days) | Days 142–151 (10 days) | Days 153–162 (10 days) | Days 164–173 (10 days) | Days 175–190 (16 days) | 2026-07-10 to 2026-07-31 |

**Continuity Audit:**
- Every OOS test partition is entirely unseen by prior training, validation, or calibration partitions.
- Out-of-sample periods advance chronologically without overlap.

---

## 5. Authoritative Trade-Level Accounting Integration

Every trade simulated during the walk-forward evaluation must produce a `TradeAccountingRecord` adhering to the following decomposition:

$$R_{\text{net}} = R_{\text{market}} - \Delta_{\text{entry\_slip}} - \Delta_{\text{exit\_slip}} - C_{\text{statutory}}$$

### Component Standard:
1. **Benchmark Entry Price ($P_{\text{entry, bench}}$):** Fill bar open without execution friction.
2. **Actual Entry Price ($P_{\text{entry, actual}}$):** Fill price adjusted by adverse entry slippage ($0.5 \cdot \text{slippage\_pct}$).
3. **Benchmark Exit Price ($P_{\text{exit, bench}}$):** Market exit price (barrier hit or time expiry close).
4. **Actual Exit Price ($P_{\text{exit, actual}}$):** Exit price adjusted by adverse exit slippage ($0.5 \cdot \text{slippage\_pct}$).
5. **Gross Market Return ($R_{\text{market}}$):**
   $$R_{\text{market}} = \frac{\text{Direction} \cdot (P_{\text{exit, bench}} - P_{\text{entry, bench}})}{P_{\text{entry, bench}}}$$
6. **Total Execution Friction:**
   $$\text{Friction} = \frac{|P_{\text{entry, actual}} - P_{\text{entry, bench}}|}{P_{\text{entry, bench}}} + \frac{|P_{\text{exit, actual}} - P_{\text{exit, bench}}|}{P_{\text{entry, bench}}} + \text{Fees}_{\text{statutory}}$$

**Strict Invariant:** Changing brokerage, turnover taxes, or slippage models must **never alter $R_{\text{market}}$**.

---

## 6. Stratified Regime Evaluation

Performance within each OOS partition must be evaluated both in aggregate and segmented across macro market conditions:

### 6.1 Market Trend Alignment
- **Bullish Regime:** NIFTY 50 1-hour return > 0 and 20-period EMA slope > 0.
- **Bearish Regime:** NIFTY 50 1-hour return < 0 and 20-period EMA slope < 0.
- **Choppy / Sideways Regime:** NIFTY 50 trading within opening range ($\pm 0.25\%$).

### 6.2 Volatility Regimes
- **Low Volatility:** Realized 20-period volatility below sample 33rd percentile.
- **Normal Volatility:** Realized volatility between 33rd and 66th percentile.
- **High Volatility (Expansion):** Realized volatility above 66th percentile.

### 6.3 Cross-Sectional Relative Strength
- **Outperforming:** Stock return exceeds NIFTY 50 return over identical rolling window.
- **Underperforming:** Stock return lags NIFTY 50 return.

---

## 7. Mandatory Economic Promotion Gates

Before any model or strategy candidate can be considered for shadow execution or paper capital allocation, it must satisfy all seven quantitative gates across the combined walk-forward out-of-sample periods:

```
+------------------------------------+---------------------------------------+-----------------------------+
| Gate Criterion                     | Minimum Hurdle Threshold              | Rationale                   |
+------------------------------------+---------------------------------------+-----------------------------+
| 1. Net Expectancy                  | > +5.0 bps per trade after all costs  | Positive economic edge      |
| 2. Net Profit Factor               | >= 1.25                               | Gross wins exceed losses    |
| 3. Maximum Compounded Drawdown     | <= 20.0% of peak equity               | Capital preservation        |
| 4. Trade Sample Size               | N >= 300 trades across OOS periods    | Statistical reliability     |
| 5. Fold Consistency                | At least 4 of 5 folds positive net    | No single-day outlier bias  |
| 6. Statistical Significance        | One-tailed t-test p-value < 0.01      | Reject random walk null     |
| 7. Cross-Symbol Breadth            | Positive net edge across >= 6 symbols | Not concentrated in 1 stock |
+------------------------------------+---------------------------------------+-----------------------------+
```
