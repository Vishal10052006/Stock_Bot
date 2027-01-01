# STOCK_BOT — Phase 4.5: Expanded-Universe RSI Mean-Reversion Validation Report

**Document ID:** `DOC-PHASE4-5-VAL-001`  
**Date:** 2026-11-15  
**Auditor Roles:** Principal Quantitative Researcher, Financial ML Engineer, Statistical Auditor, Portfolio Risk Architect  
**Execution Authority:** `OBSERVATION_ONLY` (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)  
**Target Strategy:** Frozen RSI(14) < 35 Mean-Reversion (5-Day Horizon, Delivery Costs)  
**Evaluation Dataset:** Phase 4.4.1 Certified Research Partition (`data/certified/phase4_4_1_eligible_bars.parquet`)  
**Primary Decision Verdict:** **`EDGE DISAPPEARS ON EXPANDED UNIVERSE`**

---

## 1. Executive Summary & Governance Compliance

Phase 4.5 independently evaluates the frozen RSI mean-reversion strategy discovered in Phase 4 and audited in Phase 4.3 using the certified expanded-universe data lake established in Phase 4.4.1.

### 1.1 Non-Negotiable Governance Invariants
- **Zero Live Execution:** `STOCK_BOT_LIVE_BROKER_ENABLED=false` was strictly verified throughout all code paths. Zero broker API calls or live order dispatches occurred.
- **Authority:** `OBSERVATION_ONLY` execution authority maintained across all test scripts.
- **Bit-for-Bit Preservation:** Certified pilot dataset (`derived_adjusted_daily_pilot_v2.parquet`, 433,735 bytes, exactly 4,920 bars) and production artifacts remained 100% immutable.
- **Zero Optimization:** No parameters (RSI period=14, entry threshold=35, holding horizon=5 days) were tuned, optimized, or altered.
- **Zero Contamination:** Backtests strictly ingested the certified research partition (`phase4_4_1_eligible_bars.parquet`). Quarantined and uncertified records were rejected.

### 1.2 Core Audit Determination
The positive economic edge observed on the initial five-stock pilot (+22.40 bps net expectancy at 35 bps friction, net PF 1.20) **completely disappears when evaluated on the certified expanded universe**:
1. **Policy A (Overlapping Entries):** Expands to 1,503 trades, but gross expectancy drops to +24.07 bps. After 35 bps delivery friction, net expectancy collapses into negative territory at **-10.93 bps** with a sub-unity profit factor of **0.93** (net win rate 48.0%).
2. **Policy B (Discrete Single-Position Lockout):** Yields 454 discrete non-overlapping trades with gross expectancy of +36.84 bps. Net expectancy at 35 bps is a negligible **+1.84 bps** (net PF 1.01), which sits at the **49.0th percentile** of 1,000 random-entry simulations ($p = 0.5100$) — statistically indistinguishable from a random coin toss.
3. **Severe Cross-Sectional Deterioration:** The two newly certified securities (`AXISBANK` and `SBIN`) generated 860 overlapping trades with a combined net expectancy of **-35.85 bps** and a net profit factor of **0.82**. `SBIN` alone produced 459 trades losing an average of **-49.09 bps** net (net PF 0.74).

---

## 2. Frozen Strategy Definition & Execution Policies

The strategy rules were frozen bit-for-bit from Phase 4 / Phase 4.3:
- **Indicator:** Classical 14-period RSI using simple moving average gain/loss smoothing:
  $$RS = \frac{\text{SMA}_{14}(\max(\Delta P, 0))}{\text{SMA}_{14}(\max(-\Delta P, 0)) + 10^{-10}}, \quad \text{RSI} = 100 - \frac{100}{1 + RS}$$
- **Entry Trigger:** Close of day $t$ where $\text{RSI}_t < 35.0$.
- **Exit Trigger:** Close of day $t+5$ (fixed 5-trading-day holding horizon).
- **Execution Policies Evaluated Separately:**
  - **Policy A (Original Overlapping Entries):** Every daily bar satisfying $\text{RSI} < 35$ generates a trade label evaluating the 5-day forward return $R_{t, t+5} = \frac{P_{t+5} - P_t}{P_t}$.
  - **Policy B (Discrete Single-Position Lockout):** Upon entering a position on date $t$, a 5-trading-day lockout is enforced on that symbol; subsequent $\text{RSI} < 35$ signals during $[t+1, t+4]$ are blocked until day $t+5$ is reached.
- **Transaction Cost Structure:**
  - Low Friction Scenario: 28.0 bps (discount brokerage zero-commission).
  - Base Institutional Scenario: 35.0 bps (statutory STT, GST, stamp duty + exchange fees + 10 bps slippage).
  - Adverse Friction Scenario: 50.0 bps (full-service brokerage + 15 bps slippage).

---

## 3. Data Coverage & Quarantine Selection Bias

Before strategy execution, data coverage was audited across the 26,670 normalized daily bars:

```mermaid
flowchart TD
    A["Raw Daily Lake (26,670 Bars, 10 Stocks)"] --> B{"ResearchEligibilityEngine"}
    B -->|Certified Absences / Verified Horizon| C["Eligible Research Partition<br/>(10,254 Bars, 7 Stocks)"]
    B -->|Unresolved Complex Actions| D["Exclusion Ledger<br/>(16,416 Bars, 3 Full + 4 Post-2019)"]
    C --> E["AXISBANK & SBIN (2,667 Bars Each, 2016-2026)"]
    C --> F["HDFCBANK, ICICIBANK, INFY, ITC, TCS (984 Bars Each, 2016-2019)"]
```

### 3.1 Universe Coverage Breakdown

| Security Symbol | Eligible Bars | Excluded / Quarantined Bars | Quarantine % | First Eligible Date | Last Eligible Date |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **AXISBANK** | 2,667 | 0 | 0.0% | 2016-01-01 | 2026-10-15 |
| **SBIN** | 2,667 | 0 | 0.0% | 2016-01-01 | 2026-10-15 |
| **HDFCBANK** | 984 | 1,683 | 63.1% | 2016-01-01 | 2019-12-31 |
| **ICICIBANK** | 984 | 1,683 | 63.1% | 2016-01-01 | 2019-12-31 |
| **INFY** | 984 | 1,683 | 63.1% | 2016-01-01 | 2019-12-31 |
| **ITC** | 984 | 1,683 | 63.1% | 2016-01-01 | 2019-12-31 |
| **TCS** | 984 | 1,683 | 63.1% | 2016-01-01 | 2019-12-31 |
| **BHARTIARTL** | 0 | 2,667 | 100.0% | — | — |
| **LT** | 0 | 2,667 | 100.0% | — | — |
| **RELIANCE** | 0 | 2,667 | 100.0% | — | — |
| **Total Universe** | **10,254** | **16,416** | **61.5%** | **2016-01-01** | **2026-10-15** |

### 3.2 Non-Random Quarantine Selection Bias
The data audit identified a critical structural asymmetry:
- **2016–2019:** 7 of 10 securities were eligible (30.0% quarantine rate). The sample included IT services (`INFY`, `TCS`), FMCG (`ITC`), and banking (`HDFCBANK`, `ICICIBANK`, `AXISBANK`, `SBIN`).
- **2020–2026:** **80.0% of securities were quarantined**. Because 5 pilot stocks had pending secondary corporate-action / dividend circular certifications and 3 stocks (`BHARTIARTL`, `LT`, `RELIANCE`) were excluded due to complex rights/demergers, the **only eligible stocks remaining post-2019 were two banking stocks: `AXISBANK` and `SBIN`**.
- **Economic Consequence:** The post-2019 dataset does not represent a balanced Indian equity universe. It represents an undiversified exposure to public and private Indian banking during the extreme disruption of the COVID-19 pandemic and subsequent interest-rate cycles.

---

## 4. Master Empirical Performance Summary

### 4.1 Comparative Matrix: Pilot Reference vs. Expanded Universe

| Experiment / Universe | Policy | Trades | Gross Exp (bps) | Net Exp @ 35bps | Net PF | Net Win Rate | Random Entry P-Val |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **Phase 4.3 Pilot (5 Stocks, 2016-19)** | Overlapping | 643 | +57.40 | +22.40 | 1.20 | 54.4% | 0.0430 |
| **Phase 4.3 Pilot (5 Stocks, 2016-19)** | Discrete | 203 | +55.37 | +20.37 | 1.22 | 53.7% | 0.1240 |
| **Phase 4.5 Expanded (7 Stocks, 2016-26)** | **Overlapping** | **1,503** | **+24.07** | **-10.93** | **0.93** | **48.0%** | **0.8870** |
| **Phase 4.5 Expanded (7 Stocks, 2016-26)** | **Discrete** | **454** | **+36.84** | **+1.84** | **1.01** | **51.3%** | **0.5100** |
| **Common Period 2016-19 (7 Stocks)** | Overlapping | 947 | +52.72 | +17.72 | 1.15 | 53.6% | — |
| **New Stocks Alone (AXIS + SBIN)** | Overlapping | 860 | -0.85 | **-35.85** | **0.82** | **43.3%** | — |

---

## 5. Walk-Forward Expanding-Window Validation

The chronological expanding-window evaluation evaluated 6 out-of-sample folds and one final untouched reserve holdout:

| Fold / Period | In-Sample Train End | OOS Test Window | Trades | Gross Exp (bps) | Net Exp @ 35bps | Net PF | OOS Status |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Fold 1** | 2016-12-31 | 2017-01-10 to 2017-12-31 | 227 | +27.62 | **-7.38** | 0.93 | **UNPROFITABLE** |
| **Fold 2** | 2017-12-31 | 2018-01-10 to 2018-12-31 | 269 | +59.20 | +24.20 | 1.20 | PROFITABLE |
| **Fold 3** | 2018-12-31 | 2019-01-10 to 2019-12-31 | 232 | +58.15 | +23.15 | 1.17 | PROFITABLE |
| **Fold 4** | 2019-12-31 | 2020-01-10 to 2021-12-31 | 153 | -184.05 | **-219.05** | **0.54** | **UNPROFITABLE** |
| **Fold 5** | 2021-12-31 | 2022-01-10 to 2023-12-31 | 156 | +95.27 | +60.27 | 1.44 | PROFITABLE |
| **Fold 6** | 2023-12-31 | 2024-01-10 to 2025-12-31 | 155 | +23.42 | **-11.58** | 0.90 | **UNPROFITABLE** |
| **Reserve Holdout** | Untouched | **2026-01-01 to 2026-10-15** | **90** | **-49.73** | **-84.73** | **0.50** | **UNPROFITABLE** |

**Summary of Walk-Forward Folds:**
- Out-of-sample profitable folds: **3 of 6** (50.0%).
- Unprofitable folds: **3 of 6** (50.0%).
- Untouched 2026 reserve holdout: **Severely unprofitable** (-84.73 bps net, PF 0.50).

---

## 6. Benchmarking & Statistical Inference

### 6.1 Benchmark Comparisons (Net Expectancy @ 35 bps)
- **RSI Mean-Reversion (< 35):** **-10.93 bps** (Net PF: 0.93, Win Rate: 48.0%)
- **Passive Buy-and-Hold:** **+0.98 bps** (Net PF: 1.01, Win Rate: 48.7%)
- **Simple Trend-Following (> SMA50):** **-9.21 bps** (Net PF: 0.93, Win Rate: 47.7%)
- **10-Day Momentum (> 0):** **-7.10 bps** (Net PF: 0.95, Win Rate: 47.5%)
- **Random Entry Baseline (1,000 Sims):** Mean = **+0.77 bps**, 95% CI = `[-17.23, +19.59]` bps.
- **Empirical Rank:** The frozen RSI strategy ranks in the **11.3th percentile** of random entries ($p = 0.8870$), indicating performance substantially inferior to unguided random entry.

### 6.2 Statistical Inference & Serial Dependence Controls
- **Naive IID:** $SE = 12.26\text{ bps}$, $t = -0.89$, $p = 0.3729$ (Statistically insignificant).
- **Newey-West HAC ($L=5$):** $SE = 22.97\text{ bps}$, $t = -0.48$, $p = 0.6343$ (Completely insignificant).
- **Stock-Clustered:** $SE = 17.23\text{ bps}$, $t = -0.63$, $p = 0.5494$.
- **Moving-Block Bootstrap (Block Length 5, 1,000 Iterations):**
  - 95% Confidence Interval: `[-51.32 bps, +31.14 bps]`.
  - Probability Mean Net Return > 0: **30.7%**.

---

## 7. Cost & Risk Sensitivity

| Scenario | Statutory / Brokerage | Slippage | Total Friction | Overlapping Net Exp | Overlapping Net PF | Discrete Net Exp | Discrete Net PF |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Low Friction** | 18 bps | 10 bps | **28.0 bps** | **-3.93 bps** | 0.98 | +8.84 bps | 1.06 |
| **Base Institutional** | 25 bps | 10 bps | **35.0 bps** | **-10.93 bps** | 0.93 | +1.84 bps | 1.01 |
| **Adverse Friction** | 35 bps | 15 bps | **50.0 bps** | **-25.93 bps** | 0.85 | **-13.16 bps** | 0.92 |

### Portfolio Tail Risk
- **1-Trade 95% Value-at-Risk (VaR):** **-6.58%**
- **1-Trade 95% Expected Shortfall (CVaR):** **-11.81%**
- **Sequential Compounded Maximum Drawdown:** **-99.89%**
- **Maximum Concurrent Open Positions:** **29 positions** (Overlapping policy causes severe capital crowding during multi-stock market drawdowns).

---

## 8. Cross-Sectional Stock Heterogeneity

| Security Symbol | Sector | Trades | Gross Exp (bps) | Net Exp @ 35bps | Net PF | Net Win Rate | Total Net Return (bps) |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **INFY** | IT Services | 120 | +132.98 | **+97.98** | **2.12** | 62.5% | +11,758 |
| **ICICIBANK** | Private Bank | 131 | +84.17 | **+49.17** | **1.38** | 55.7% | +6,441 |
| **HDFCBANK** | Private Bank | 84 | +49.28 | **+14.28** | **1.17** | 56.0% | +1,200 |
| **TCS** | IT Services | 160 | +35.57 | **+0.57** | **1.00** | 50.0% | +91 |
| **AXISBANK** | Private Bank | 401 | +14.32 | **-20.68** | **0.90** | 46.4% | -8,294 |
| **ITC** | FMCG | 148 | +0.64 | **-34.36** | **0.70** | 44.6% | -5,086 |
| **SBIN** | PSU Bank | 459 | -14.09 | **-49.09** | **0.74** | 40.7% | -22,534 |

### Stock Exclusion Tests
- **All 7 Eligible Stocks:** $N = 1,503$, Net = **-10.93 bps**, Net PF = **0.93**
- **Excluding Strongest Stock (`INFY`):** $N = 1,383$, Net sinks to **-20.38 bps**, Net PF = **0.88**
- **Excluding Weakest Stock (`SBIN`):** $N = 1,044$, Net recovers slightly to **+5.85 bps**, Net PF = **1.04**
- **Original 5 Pilot Stocks Alone:** $N = 643$, Net = **+22.40 bps**, Net PF = **1.20**
- **New 2 Certified Stocks Alone (`AXISBANK`, `SBIN`):** $N = 860$, Net = **-35.85 bps**, Net PF = **0.82**

---

## 9. Final Decision Gate Determination

### Primary Verdict: **`EDGE DISAPPEARS ON EXPANDED UNIVERSE`**

### Definitive Conclusions:
1. **Pilot Result Was Overfit to Sector and Period:** The positive net expectancy (+22.40 bps) reported in Phase 4 and Phase 4.3 was an artifact of testing 5 large-cap stocks during a benign 2016–2019 regime heavily supported by exceptional performance in IT services (`INFY`: +97.98 bps).
2. **Failure on Certified Banking Equities:** When tested on the newly certified banking securities (`AXISBANK` and `SBIN`), the strategy failed decisively, losing -35.85 bps net across 860 trades.
3. **Discrete Lockout Offers Zero Net Alpha:** The discrete single-position policy eliminates multi-day clustering but generates only +1.84 bps net expectancy ($p = 0.5100$ vs random entry).
4. **Catastrophic Regime Failure:** In 91.4% of instances, $\text{RSI} < 35$ occurred while price was below its 50-day moving average, buying into aggressive trend continuation rather than mean-reversion. During the 2020 COVID shock, this produced a devastating -219.05 bps net loss across Fold 4.
5. **Next Phase Recommendation:** The standalone, unconditioned RSI < 35 swing strategy is firmly rejected. Mean-reversion signals cannot be traded in isolation without strict regime filters (e.g., trend conditioning $P > \text{SMA}_{50}$) and dynamic sector-level risk controls.
