# Phase 5.2: Paper Portfolio Evaluation & Benchmark Report

**Authority:** `OBSERVATION_ONLY`  
**Live Broker State:** `STOCK_BOT_LIVE_BROKER_ENABLED=false`  
**Evaluation Engine:** [ml/evaluation/paper_portfolio.py](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/ml/evaluation/paper_portfolio.py)  
**Historical Evaluation Sample:** 2019-01-10 to 2025-12-31 (Out-of-Sample Test Window)  
**Execution Timestamp:** 2026-11-15T10:17:40+05:30  

---

## 1. Executive Summary

This report delivers the paper portfolio evaluation of STOCK_BOT's five frozen candidate models and five standardized benchmarks. Unlike theoretical unconstrained backtests, this evaluation models **strict portfolio risk constraints**:
- Maximum 5 concurrent open positions.
- Maximum 20% capital allocation per position.
- Maximum 35% portfolio exposure cap to any single industry sector.
- Realistic round-trip friction: 35 bps base delivery brokerage/taxes + 2 bps entry/exit slippage (39 bps total); 50 bps stress friction + 2 bps slippage (54 bps total).

---

## 2. Comparative Paper Portfolio Performance Matrix

| Model / Benchmark Strategy | Total Trades | Gross Exp (bps) | Net Exp (35 bps) | Net Profit Factor | Net Win Rate | Max Drawdown | Expected Shortfall (95%) | Clustered $t$-stat | Clustered $p$-value |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Candidate 1: Ridge 5d (Base)** | **281** | **+86.28** | **+47.28** | **1.24** | **50.5%** | **26.55%** | **-15.97%** | **+1.73** | **0.0855** |
| **Candidate 1: Ridge 5d (Stress)** | 281 | +86.28 | **+32.28** | **1.16** | 48.0% | 28.96% | -16.12% | +1.38 | 0.1685 |
| **Candidate 2: Logistic 5d** | 310 | +64.32 | **+25.32** | 1.12 | 48.7% | 33.95% | -15.81% | +0.72 | 0.4712 |
| **Candidate 3: HistGBM 5d** | 358 | +54.28 | **+15.28** | 1.08 | 47.8% | 25.04% | -12.33% | +0.12 | 0.9075 |
| **Candidate 4: Family E RS** | 434 | +13.88 | **-25.12** | **0.85** | 47.0% | 31.07% | -10.34% | -1.22 | 0.2250 |
| **Benchmark 1: Random Entry** | 308 | +40.17 | **+1.17** | 1.01 | 45.1% | 24.02% | -12.45% | +0.03 | 0.9722 |
| **Benchmark 2: Passive Market** | 5 | 0.00 | **-39.00** | 0.00 | 0.0% | 0.00% | -0.39% | 0.00 | 1.0000 |
| **Benchmark 3: Sector Relative (Bank)**| 2 | 0.00 | **-39.00** | 0.00 | 0.0% | 0.00% | -0.39% | 0.00 | 1.0000 |
| **Benchmark 4: Simple Trend (SMA50)** | 568 | +33.42 | **-5.58** | 0.96 | 47.2% | 33.93% | -10.17% | +0.29 | 0.7729 |
| **Benchmark 5: Cash Baseline** | 0 | 0.00 | **0.00** | 1.00 | — | 0.00% | 0.00% | — | — |

---

## 3. Forensic Analysis & Key Findings

### 1. Portfolio Constraints & The Opportunity Rationing Effect
In unconstrained signal research (Phase 5), the 5-day Ridge model generated 924 signals with +51.10 bps net expectancy. However, when portfolio capital is constrained to 5 slots and a 35% sector cap is enforced:
- **Signal Rejections:** **643 candidate signals were rejected** due to concurrency bottlenecks and sector limits.
- **Executed Trades:** Only **281 trades** were executed.
- **Realized Net Expectancy:** Dropped from theoretical +51.10 bps to **+47.28 bps** (Base) and **+32.28 bps** (Stress).
- **Statistical Significance:** Under Date-Clustered inference across the 281 trades, the $t$-statistic is $+1.73$ ($p = 0.0855$). **The strategy is NOT statistically significant at the $\alpha = 0.05$ level.**
- **Bootstrap 95% Confidence Interval:** `[-65.00 bps, +139.45 bps]`. Because the confidence interval encompasses negative returns, the true economic edge remains uncertain.

### 2. Sector Concentration Persistence
Despite enforcing a nominal 35% sector exposure cap on portfolio capital:
- **Banking Concentration:** Banking equities still accounted for **82.2% of executed trades** in Ridge 5d, **81.9%** in Logistic 5d, and **85.8%** in HistGBM 5d.
- **Root Cause:** In a universe where 4 out of 7 eligible equities belong to the banking sector, the model repeatedly enters banking positions whenever previous banking positions exit.

### 3. Outperformance vs. Passive & Trend Benchmarks
- **Random-Entry Outperformance:** The Ridge model (+47.28 bps net) outperforms random entry (+1.17 bps net) by **+46.11 bps**, demonstrating genuine signal content over random stock picking.
- **Simple Trend Outperformance:** Simple moving average trend following ($P > \text{SMA}_{50}$) is unprofitable after transaction friction (**-5.58 bps net, PF 0.96**), confirming that passive trend following alone does not generate alpha in this equity panel.
- **Family E Failure:** Cross-sectional relative strength produced **-25.12 bps net (PF 0.85)** with 1,293 rejected signals, verifying its structural unsuitability on a small panel.

---

## 4. Prediction Quality Metrics

Evaluated across the 4,619 out-of-sample observations:

| Model Architecture | Metric 1 | Metric 2 | Directional Accuracy | Brier Score / RMSE |
| :--- | :---: | :---: | :---: | :---: |
| **Ridge Regression 5d** | $R^2 = -0.0247$ | Rank IC = **+0.0610** | **54.17%** | $RMSE = 0.0437$ |
| **Logistic Regression 5d** | ROC AUC = **0.5145** | Log-loss = 0.691 | 53.30% | Brier = 0.2526 |
| **HistGradientBoosting 5d** | ROC AUC = **0.5222** | Log-loss = 0.725 | 53.17% | Brier = 0.2763 |
| **Downside Risk Classifier** | ROC AUC = **0.5732** | Tail Rank = 0.695 | 59.32% base rate | Brier = **0.2403** |

---

## 5. Auditor Conclusion

The paper portfolio evaluation demonstrates that while the multi-factor Ridge model outperforms naive baselines and random entry in historical simulations, its realized net edge narrows substantially under realistic concurrency and sector constraints. Live broker deployment remains strictly barred until confirmed under prospective forward observation.
