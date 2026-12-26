# STOCK_BOT — Phase 4.5: Cross-Sectional Stock Heterogeneity & Robustness Report

**Document ID:** `DOC-PHASE4-5-CROSS-001`  
**Date:** 2026-11-15  
**Auditor:** Principal Quantitative Researcher, Financial ML Engineer, Portfolio Risk Architect  
**Execution Authority:** `OBSERVATION_ONLY` (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)  
**Evaluation Target:** Cross-Sectional Robustness of Frozen RSI(14) < 35 Strategy Across Eligible Securities  
**Dataset:** Phase 4.4.1 Certified Research Partition (`phase4_4_1_eligible_bars.parquet`)  

---

## 1. Executive Summary

This report analyzes whether the empirical performance of the frozen RSI mean-reversion strategy is uniform across equities or heavily concentrated in specific securities.

The investigation reveals **extreme cross-sectional heterogeneity and severe fragility**:
1. **The Pilot Was Subsidized by Tech:** In the initial 5-stock pilot (2016–2019), profitability was overwhelmingly driven by a single stock: `INFY` (+97.98 bps net expectancy, net PF 2.12).
2. **Failure on PSU and Retail Banking:** The strategy failed catastrophically on the newly added certified banking securities (`AXISBANK` and `SBIN`). Across 860 combined trades, the new stocks produced an average net loss of **-35.85 bps** (net PF 0.82).
3. **PSU Banking Structural Defect:** `SBIN` alone generated 459 trades with an average net expectancy of **-49.09 bps** and net PF of **0.74**, producing a cumulative drag of **-22,534 bps** that erased all gains from the rest of the portfolio combined.
4. **Sector Divergence:** While IT services exhibited mean-reverting tendencies after RSI dips, banking stocks (especially state-owned lenders) exhibited severe downward momentum continuation.

---

## 2. Granular Cross-Sectional Performance Matrix

All metrics computed under Policy A (Overlapping Entries) at 35.0 bps delivery friction:

| Security Symbol | GICS Sector | Ownership | Evaluated Trades | Gross Exp (bps) | Net Exp @ 35bps | Gross PF | Net PF | Net Win Rate | Cumulative Net Return (bps) |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **INFY** | IT Services | Private | 120 | +132.98 | **+97.98** | 2.88 | **2.12** | 62.5% | **+11,758** |
| **ICICIBANK** | Private Banking | Private | 131 | +84.17 | **+49.17** | 1.74 | **1.38** | 55.7% | **+6,441** |
| **HDFCBANK** | Private Banking | Private | 84 | +49.28 | **+14.28** | 1.72 | **1.17** | 56.0% | **+1,200** |
| **TCS** | IT Services | Private | 160 | +35.57 | **+0.57** | 1.34 | **1.00** | 50.0% | **+91** |
| **AXISBANK** | Private Banking | Private | 401 | +14.32 | **-20.68** | 1.07 | **0.90** | 46.4% | **-8,294** |
| **ITC** | FMCG / Tobacco | Private | 148 | +0.64 | **-34.36** | 1.01 | **0.70** | 44.6% | **-5,086** |
| **SBIN** | PSU Banking | State-Owned | 459 | -14.09 | **-49.09** | 0.92 | **0.74** | 40.7% | **-22,534** |
| **Total / Portfolio** | — | — | **1,503** | **+24.07** | **-10.93** | **1.17** | **0.93** | **48.0%** | **-16,424** |

---

## 3. Exclusion and Leave-One-Out Sensitivity Experiments

To rigorously test whether strategy viability depends on specific outlier securities, we conducted structured leave-one-out and cohort exclusion experiments:

```mermaid
flowchart LR
    A["All 7 Stocks (-10.93 bps)"] --> B["Exclude INFY (-20.38 bps)"]
    A --> C["Exclude SBIN (+5.85 bps)"]
    A --> D["Original 5 Pilot (+22.40 bps)"]
    A --> E["New 2 Stocks Alone (-35.85 bps)"]
```

### 3.1 Quantitative Results of Exclusion Tests

| Experiment Scope | Trades | Gross Exp (bps) | Net Exp @ 35bps | Net PF | Net Win Rate | Net Alpha Assessment |
| :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| **Full Eligible Universe (7 Stocks)** | 1,503 | +24.07 | **-10.93** | 0.93 | 48.0% | Negative net edge |
| **Strongest Stock Excluded (`INFY`)** | 1,383 | +14.62 | **-20.38** | 0.88 | 46.8% | Performance collapses further |
| **Weakest Stock Excluded (`SBIN`)** | 1,044 | +40.85 | **+5.85** | 1.04 | 51.2% | Marginal edge, fails statistical significance |
| **Original 5 Pilot Stocks Alone** | 643 | +57.40 | **+22.40** | 1.20 | 54.4% | Phase 4.3 baseline replicated exactly |
| **New 2 Certified Stocks Alone (`AXIS` + `SBIN`)** | 860 | -0.85 | **-35.85** | 0.82 | 43.3% | **Decisive strategy failure** |

---

## 4. Sector-Level Structural Analysis

### 4.1 IT Services (`INFY`, `TCS`): Mean-Reverting Dynamics
- Combined Trades: 280 trades.
- Net Expectancy @ 35bps: **+42.32 bps** (Net PF 1.48).
- **Economic Driver:** IT services firms operate with high cash reserves, steady USD export earnings, and strong institutional following. Oversold RSI dips in IT shares during 2016–2019 were frequently driven by transient quarterly margin misses or currency fluctuations that rapidly mean-reverted over 5 trading sessions.

### 4.2 PSU Banking (`SBIN`): Downward Momentum and Credit Cycles
- Trades: 459 trades.
- Net Expectancy @ 35bps: **-49.09 bps** (Net PF 0.74).
- **Economic Driver:** State Bank of India endured multiple severe non-performing asset (NPA) cleanup cycles, asset quality reviews (AQR), and capital dilution events. When `SBIN` broke below RSI 35, it was almost always reacting to fundamental deterioration or structural asset quality concerns. Dips did not mean-revert; instead, selling pressure cascaded downward over subsequent weeks.

### 4.3 Private Banking (`AXISBANK`, `HDFCBANK`, `ICICIBANK`): Mixed Bifurcation
- While `ICICIBANK` (+49.17 bps) and `HDFCBANK` (+14.28 bps) showed positive results during 2016–2019, `AXISBANK` (-20.68 bps over 2016–2026) suffered during the 2020 COVID shock and mid-cycle bad debt recognition.

---

## 5. Discrete Lockout Policy by Stock

When the Discrete Single-Position Lockout (Policy B) is enforced, trade counts decrease by ~70%, but cross-sectional divergence remains pronounced:

| Security Symbol | Discrete Trades | Gross Exp (bps) | Net Exp @ 35bps | Net PF | Net Win Rate |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **ICICIBANK** | 46 | +99.77 | **+64.77** | 1.54 | 58.7% |
| **HDFCBANK** | 29 | +93.67 | **+58.67** | 1.77 | 62.1% |
| **INFY** | 36 | +76.73 | **+41.73** | 1.43 | 61.1% |
| **ITC** | 45 | +37.82 | **+2.82** | 1.03 | 48.9% |
| **AXISBANK** | 117 | +36.54 | **+1.54** | 1.01 | 51.3% |
| **TCS** | 47 | +27.34 | **-7.66** | 0.94 | 46.8% |
| **SBIN** | 134 | -4.51 | **-39.51** | 0.78 | 45.5% |
| **Total / Portfolio** | **454** | **+36.84** | **+1.84** | **1.01** | **51.3%** |

Even under discrete lockout, `SBIN` loses -39.51 bps net across 134 independent trades, dragging portfolio expectancy down to +1.84 bps.

---

## 6. Audit Verdict on Cross-Sectional Robustness

1. **Extreme Asymmetry:** The positive expectancy of the frozen RSI strategy was not a general market phenomenon, but an artifact of the specific 5 pilot stocks chosen.
2. **New Stock Failure:** Evaluating the strategy on `AXISBANK` and `SBIN` produces 860 trades with an aggregate net loss of -35.85 bps.
3. **Conclusion:** The frozen RSI mean-reversion strategy is **cross-sectionally fragile and fails to generalize** to the broader Indian equity universe.
