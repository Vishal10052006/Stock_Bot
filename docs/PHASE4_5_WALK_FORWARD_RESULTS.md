# STOCK_BOT — Phase 4.5: Walk-Forward Expanding-Window Results Report

**Document ID:** `DOC-PHASE4-5-WF-001`  
**Date:** 2026-11-15  
**Auditor:** Principal Quantitative Researcher, Financial ML Engineer, Statistical Auditor  
**Execution Authority:** `OBSERVATION_ONLY` (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)  
**Evaluation Target:** Chronological Expanding-Window Walk-Forward Validation of Frozen RSI(14) < 35 Strategy  
**Data Partition:** Phase 4.4.1 Certified Research Partition (`phase4_4_1_eligible_bars.parquet`)  

---

## 1. Walk-Forward Methodology & Temporal Hygiene

To prevent lookahead bias, information leakage, and serial label distortion, the evaluation followed a strict chronological expanding-window architecture:
1. **Purged Labels:** The 5-day forward return labels $R_{t, t+5}$ require 5 future exchange sessions. All labels overlapping the boundary between training and testing were strictly purged.
2. **Embargo Period:** A minimum 10-calendar-day (equivalent to $\ge 5$ trading sessions) embargo was enforced between the end of the training window and the start of out-of-sample (OOS) testing.
3. **No Retraining or Parameter Tuning:** Because the strategy is frozen (RSI period=14, entry threshold=35, horizon=5 days), the training phase is used strictly for parameter invariance verification and baseline distribution estimation; no hyperparameter tuning was performed on OOS data.
4. **Untouched Final Reserve Period:** The period from **2026-01-01 to 2026-10-15** was set aside as an untouched final out-of-sample holdout.

```mermaid
flowchart TD
    subgraph Folds ["Expanding Chronological Windows"]
        F1["Fold 1: Train 2016 -> OOS 2017 (227 trades)"]
        F2["Fold 2: Train 2016-17 -> OOS 2018 (269 trades)"]
        F3["Fold 3: Train 2016-18 -> OOS 2019 (232 trades)"]
        F4["Fold 4: Train 2016-19 -> OOS 2020-21 (153 trades)"]
        F5["Fold 5: Train 2016-21 -> OOS 2022-23 (156 trades)"]
        F6["Fold 6: Train 2016-23 -> OOS 2024-25 (155 trades)"]
        RES["Untouched Reserve Holdout: 2026 (90 trades)"]
    end
```

---

## 2. Master Walk-Forward Fold Performance Table

| Fold | Training Window | OOS Window | Active Stocks | OOS Trades | Gross Exp (bps) | Net Exp @ 35bps | Gross PF | Net PF | Net Win Rate | Profitable Fold? |
| :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **1** | 2016-01-01 to 2016-12-31 | 2017-01-10 to 2017-12-31 | 7 | 227 | +27.62 | **-7.38** | 1.18 | **0.93** | 44.5% | **NO** |
| **2** | 2016-01-01 to 2017-12-31 | 2018-01-10 to 2018-12-31 | 7 | 269 | +59.20 | **+24.20** | 1.63 | **1.20** | 48.3% | **YES** |
| **3** | 2016-01-01 to 2018-12-31 | 2019-01-10 to 2019-12-31 | 7 | 232 | +58.15 | **+23.15** | 1.60 | **1.17** | 50.9% | **YES** |
| **4** | 2016-01-01 to 2019-12-31 | 2020-01-10 to 2021-12-31 | 2 | 153 | -184.05 | **-219.05** | 0.63 | **0.54** | 45.8% | **NO** |
| **5** | 2016-01-01 to 2021-12-31 | 2022-01-10 to 2023-12-31 | 2 | 156 | +95.27 | **+60.27** | 2.11 | **1.44** | 58.3% | **YES** |
| **6** | 2016-01-01 to 2023-12-31 | 2024-01-10 to 2025-12-31 | 2 | 155 | +23.42 | **-11.58** | 1.18 | **0.90** | 50.3% | **NO** |
| **Res** | — (Untouched Reserve) | **2026-01-01 to 2026-10-15** | 2 | **90** | **-49.73** | **-84.73** | **0.70** | **0.50** | **43.3%** | **NO** |

---

## 3. In-Depth Fold Analysis

### 3.1 Folds 1–3 (2017–2019: Balanced Universe Era)
During Folds 1–3, all 7 certified equities were active:
- **Fold 1 (2017 OOS):** Failed to produce net profit (-7.38 bps net, PF 0.93). The market rallied strongly in 2017 with low volatility, causing oversold dips in underperforming stocks (`ITC`, `SBIN`) to continue drifting lower.
- **Folds 2 & 3 (2018–2019 OOS):** Showed moderate profitability (+24.20 bps and +23.15 bps net), primarily driven by strong mean-reversion recoveries in `INFY` (+97.98 bps overall) and `ICICIBANK` (+49.17 bps overall).

### 3.2 Fold 4 (2020–2021 OOS: The Pandemic Crisis Breakdown)
Fold 4 suffered the most catastrophic failure in the system's history:
- **Trades:** 153 trades (exclusively across `AXISBANK` and `SBIN` due to corporate action quarantine of other stocks).
- **Performance:** Gross expectancy was -184.05 bps; after 35 bps delivery friction, net expectancy fell to **-219.05 bps** (Net PF **0.54**).
- **Mechanism of Failure:** In February and March 2020, as the pandemic unfolded, Indian banking stocks broke below RSI 35 and triggered repeated entry signals. Rather than mean-reverting, prices cascaded downward through multiple circuit breakers. Because the strategy is unconditioned by broader market regimes or trend filters, it aggressively accumulated positions into an historic market freefall.

### 3.3 Fold 5 (2022–2023 OOS: Post-COVID Recovery)
Fold 5 exhibited positive performance (+60.27 bps net, PF 1.44, 156 trades), benefiting from the rapid recovery and secular bull run in Indian banking shares as credit growth revived.

### 3.4 Fold 6 (2024–2025 OOS: Sideways Consolidation)
In 2024–2025, bank stocks entered choppy, range-bound trading. Net expectancy turned negative again at **-11.58 bps** (PF 0.90, 155 trades), demonstrating that in low-directional or choppy regimes, 35 bps delivery transaction costs systematically erode any minor gross edge.

### 3.5 Untouched 2026 Reserve Period Breakdown
The final reserve period (2026-01-01 to 2026-10-15) was kept strictly untouched during all prior research phases:
- **Trades:** 90 trades.
- **Gross Expectancy:** -49.73 bps.
- **Net Expectancy @ 35bps:** **-84.73 bps**.
- **Net Profit Factor:** **0.50** (losses double gains).
- **Net Win Rate:** **43.3%**.

The negative outcome on the pristine reserve holdout confirms that the failure of the RSI strategy is not a historical artifact of 2020, but an ongoing structural defect.

---

## 4. Regime-Conditioned Breakdown Within Folds

Evaluating trades conditioned on whether the stock was trading above or below its 50-day moving average at the time of the RSI < 35 trigger:

| Regime Condition | Trade Count | % of All Trades | Gross Exp (bps) | Net Exp @ 35bps | Net PF | Net Win Rate |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **Bullish Pullback ($P > \text{SMA}_{50}$)** | 129 | 8.6% | +47.56 | **+12.56** | **1.11** | **52.7%** |
| **Downtrend Continuation ($P \le \text{SMA}_{50}$)** | 1,374 | 91.4% | +21.87 | **-13.13** | **0.92** | **47.5%** |

### Critical Insight
Over **91.4% of all historical signals** occur when a stock is already below its 50-day moving average. In these instances, RSI < 35 indicates strong downward momentum rather than a temporary oversold dip. Only 8.6% of trades represent authentic pullbacks within an established uptrend.

---

## 5. Summary Conclusion of Walk-Forward Analysis

1. **Failure of Chronological Robustness:** Only 3 of 6 out-of-sample expanding-window folds achieved positive net expectancy.
2. **Catastrophic Tail Vulnerability:** In severe market downturns, the strategy suffers massive drawdown without any exit mechanism prior to day 5.
3. **Reserve Holdout Failure:** The strategy lost -84.73 bps net during the 2026 holdout.
4. **Conclusion:** Chronological walk-forward validation decisively rejects the hypothesis that frozen RSI(14) < 35 possesses a reliable, repeatable market edge across market cycles.
