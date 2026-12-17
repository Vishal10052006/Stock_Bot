# PHASE 5.2.9: CANDIDATE PERFORMANCE & STATISTICAL QUALIFICATION

**Date:** 2026-11-15  
**Auditor:** Senior Quantitative Researcher & Risk Engineer  
**Operational Authority:** `OBSERVATION_ONLY`  
**Evaluation Cohort:** `2026-10-19` (Clean Prospective Cohort, 50 Predictions)  
**Observation Window:** Sessions 1 to 3 (`2026-10-21` to `2026-10-23`)

---

## 1. Executive Summary

This report evaluates the prospective predictive signals emitted by STOCK_BOT's five frozen candidate models on the clean session of **2026-10-19**.

Because the full 5-trading-session holding horizon matures on **2026-10-27** and Sessions 4 & 5 (`2026-10-26` and `2026-10-27`) remain unobserved in the market data repository, **final 5-day outcome settlement is blocked (`BLOCKED_MISSING_DATA`)**.

To ensure full quantitative research transparency without violating the zero premature settlement guarantee, this report provides an **intermediate 3-session path evaluation** across the three completed trading sessions (`2026-10-21`, `2026-10-22`, `2026-10-23`).

---

## 2. Realized Equity Market Context (2026-10-19 to 2026-10-23)

Between Monday, 2026-10-19, and Friday, 2026-10-23, the Indian equity market experienced sector dispersion, with Information Technology exhibiting strong momentum while Banking and FMCG lagged:

| Symbol | Sector | Entry Close (2026-10-19) | Day 1 Close (2026-10-21) | Day 2 Close (2026-10-22) | Day 3 Close (2026-10-23) | 3-Day Return ($R_{3d}$) | Interim MAE ($L_{\min}/P_0 - 1$) | Interim MFE ($H_{\max}/P_0 - 1$) |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **TCS** | IT | 2,460.90 | 2,529.00 | 2,506.90 | 2,530.00 | **+2.81%** | +0.63% | +6.67% |
| **INFY** | IT | 1,130.70 | 1,168.00 | 1,153.35 | 1,153.80 | **+2.04%** | -8.19% | +5.93% |
| **ICICIBANK** | Banking | 1,381.00 | 1,385.00 | 1,398.50 | 1,394.20 | **+0.96%** | -0.43% | +2.08% |
| **BHARTIARTL** | Telecom | 1,875.20 | 1,891.70 | 1,895.00 | 1,892.10 | **+0.90%** | -0.77% | +2.41% |
| **LT** | Industrials | 3,661.90 | 3,636.00 | 3,638.30 | 3,647.00 | **-0.41%** | -1.83% | +1.11% |
| **RELIANCE** | Energy | 1,202.00 | 1,209.00 | 1,184.50 | 1,190.00 | **-1.00%** | -3.24% | +2.69% |
| **ITC** | FMCG | 260.80 | 262.00 | 258.90 | 257.90 | **-1.11%** | -2.30% | +1.55% |
| **AXISBANK** | Banking | 1,236.00 | 1,210.00 | 1,212.00 | 1,217.50 | **-1.50%** | -3.16% | +0.61% |
| **SBIN** | Banking | 973.70 | 963.00 | 970.00 | 958.60 | **-1.55%** | -2.44% | +1.00% |
| **HDFCBANK** | Banking | 712.00 | 706.95 | 694.05 | 692.80 | **-2.70%** | -3.53% | +0.48% |

---

## 3. Candidate-by-Candidate Performance Breakdown

### 3.1 Candidate 1: Five-Day Ridge Regression (`Candidate_1_Ridge_5d`)
- **Model Type:** Linear L2 Regularized Regression ($\alpha=50.0$).
- **Frozen Artifact Hash:** `dfeb3c90bf1e84ef8a06b3a10ef8db19b84774166d3176c9f3d656b104317538`.
- **Target Variable:** 5-day continuous percentage return.

| Symbol | Predicted 5d Return ($\hat{R}$) | Predicted Direction | Realized 3d Return ($R_{3d}$) | Interim Return Error ($R_{3d} - \hat{R}$) |
| :--- | :--- | :--- | :--- | :--- |
| AXISBANK | +0.005177 (+0.52%) | +1 | -1.50% | -2.02% |
| BHARTIARTL | +0.002831 (+0.28%) | +1 | +0.90% | +0.62% |
| HDFCBANK | +0.000424 (+0.04%) | +1 | -2.70% | -2.74% |
| ICICIBANK | -0.001864 (-0.19%) | -1 | +0.96% | +1.15% |
| INFY | -0.004046 (-0.40%) | -1 | +2.04% | +2.44% |
| ITC | -0.006141 (-0.61%) | -1 | -1.11% | -0.50% |
| LT | -0.008147 (-0.81%) | -1 | -0.41% | +0.40% |
| RELIANCE | -0.010078 (-1.01%) | -1 | -1.00% | +0.01% |
| SBIN | -0.011942 (-1.19%) | -1 | -1.55% | -0.36% |
| TCS | -0.013745 (-1.37%) | -1 | +2.81% | +4.18% |

#### Statistical Evaluation:
- **Interim Pearson Correlation ($r$):** $-0.2341$ ($p = 0.5150$, not statistically significant).
- **Interim Spearman Rank IC:** $-0.2242$ ($p = 0.5334$, not statistically significant).
- **Interim Directional Accuracy:** $50.00\%$ (5 of 10 directions correct).
- **Interim MAE:** $0.0144$ ($144\text{ bps}$).
- **Interim RMSE:** $0.0193$ ($193\text{ bps}$).
- **Diagnostic:** Ridge ranked TCS as its least favorable stock ($-1.37\%$), yet TCS realized the highest positive return in the universe ($+2.81\%$). Conversely, AXISBANK was ranked highest ($+0.52\%$), yet declined $-1.50\%$.

---

### 3.2 Candidate 2: Five-Day Logistic Regression (`Candidate_2_Logistic_5d`)
- **Model Type:** Regularized Logistic Regression ($C=1.0$).
- **Frozen Artifact Hash:** `bed57843a7178de9251e9946aef5d55b7f294f04e660ee011897ef66281f33d3`.
- **Target Variable:** Binary direction ($Y = 1$ if $R_{5d} > 0$, else $0$).

| Symbol | Predicted Probability $\hat{P}(R > 0)$ | Direction ($\hat{P} > 0.5$) | Realized 3d Return Sign | Directional Match |
| :--- | :--- | :--- | :--- | :--- |
| AXISBANK | 0.541679 | **1 (LONG)** | Negative ($-1.50\%$) | **MISMATCH (0)** |
| BHARTIARTL | 0.472751 | 0 (SHORT/FLAT) | Positive ($+0.90\%$) | MISMATCH (0) |
| HDFCBANK | 0.438729 | 0 (SHORT/FLAT) | Negative ($-2.70\%$) | **MATCH (1)** |
| ICICIBANK | 0.406163 | 0 (SHORT/FLAT) | Positive ($+0.96\%$) | MISMATCH (0) |
| INFY | 0.375112 | 0 (SHORT/FLAT) | Positive ($+2.04\%$) | MISMATCH (0) |
| ITC | 0.334702 | 0 (SHORT/FLAT) | Negative ($-1.11\%$) | **MATCH (1)** |
| LT | 0.307252 | 0 (SHORT/FLAT) | Negative ($-0.41\%$) | **MATCH (1)** |
| RELIANCE | 0.281430 | 0 (SHORT/FLAT) | Negative ($-1.00\%$) | **MATCH (1)** |
| SBIN | 0.257219 | 0 (SHORT/FLAT) | Negative ($-1.55\%$) | **MATCH (1)** |
| TCS | 0.234592 | 0 (SHORT/FLAT) | Positive ($+2.81\%$) | MISMATCH (0) |

#### Statistical Evaluation:
- **Directional Accuracy:** $50.00\%$ (5 of 10).
- **Interim Brier Score:** $0.2641$.
- **Diagnostic:** The model exhibited a broad bearish bias, predicting positive return for only 1 security (AXISBANK), which was incorrect. It correctly identified negative regimes in HDFCBANK, ITC, LT, RELIANCE, and SBIN.

---

### 3.3 Candidate 3: HistGradientBoosting Classifier (`Candidate_3_HistGBM_5d`)
- **Model Type:** Histogram-based Gradient Boosting Tree ($M=100$, min samples leaf=30).
- **Frozen Artifact Hash:** `2206017170bf43e0c844d047d8a91130682cc2cfc7d002646c81b18f96bebe76`.
- **Target Variable:** Binary direction ($Y = 1$ if $R_{5d} > 0$).

| Symbol | Predicted Probability $\hat{P}(R > 0)$ | Direction ($\hat{P} > 0.5$) | Realized 3d Return Sign | Directional Match |
| :--- | :--- | :--- | :--- | :--- |
| BHARTIARTL | 0.816963 | **1** | Positive ($+0.90\%$) | **MATCH (1)** |
| HDFCBANK | 0.811570 | **1** | Negative ($-2.70\%$) | MISMATCH (0) |
| INFY | 0.759525 | **1** | Positive ($+2.04\%$) | **MATCH (1)** |
| ICICIBANK | 0.740756 | **1** | Positive ($+0.96\%$) | **MATCH (1)** |
| ITC | 0.674381 | **1** | Negative ($-1.11\%$) | MISMATCH (0) |
| LT | 0.641421 | **1** | Negative ($-0.41\%$) | MISMATCH (0) |
| TCS | 0.637914 | **1** | Positive ($+2.81\%$) | **MATCH (1)** |
| RELIANCE | 0.610732 | **1** | Negative ($-1.00\%$) | MISMATCH (0) |
| SBIN | 0.606703 | **1** | Negative ($-1.55\%$) | MISMATCH (0) |
| AXISBANK | 0.604526 | **1** | Negative ($-1.50\%$) | MISMATCH (0) |

#### Statistical Evaluation:
- **Directional Accuracy:** $40.00\%$ (4 of 10).
- **Interim Brier Score:** $0.3531$.
- **Diagnostic:** Candidate 3 predicted upward direction ($1$) for **all 10 stocks**, failing to provide cross-sectional discrimination. Its accuracy was strictly determined by the market-wide base rate of positive returns (4 / 10 = 40%).

---

### 3.4 Candidate 4: Family E Relative Strength Selector (`Candidate_4_Family_E_Rel_Strength`)
- **Model Type:** Cross-sectional 20-day momentum ranking (`selection_rule: TOP_STOCK_DAILY`).
- **Frozen Artifact Hash:** `5a35b7d5b9c1608bacd8613e1eab4bb7215369ce593852127229887a300b9bd3`.
- **Cross-Sectional Requirement:** Complete 10-symbol universe panel.

| Rank | Symbol | Stock 20-Day Relative Strength | Selection Status | Realized 3d Return ($R_{3d}$) |
| :--- | :--- | :--- | :--- | :--- |
| **1 (TOP)** | **TCS** | **+0.222772** | **SELECTED (LONG)** | **+2.81%** |
| 2 | SBIN | +0.173267 | Unselected | -1.55% |
| 3 | RELIANCE | +0.123762 | Unselected | -1.00% |
| 4 | LT | +0.074257 | Unselected | -0.41% |
| 5 | ITC | +0.024752 | Unselected | -1.11% |
| 6 | AXISBANK | -0.003573 | Unselected | -1.50% |
| 7 | INFY | -0.024752 | Unselected | +2.04% |
| 8 | ICICIBANK | -0.074257 | Unselected | +0.96% |
| 9 | HDFCBANK | -0.123762 | Unselected | -2.70% |
| 10 (BOTTOM) | BHARTIARTL | -0.173267 | Bottom Quintile | +0.90% |

#### Evaluation:
- **Selected Security:** TCS.
- **Hypothetical Return:** $+2.81\%$ gross (approx. $+2.42\%$ net after 39 bps round-trip friction).
- **Cross-Sectional Outcome:** TCS was the **#1 top performing stock** in the entire 10-symbol universe across the 3-session window.
- **Top vs Bottom Spread:** $\text{TCS } (+2.81\%) - \text{BHARTIARTL } (+0.90\%) = +1.91\%$.

---

### 3.5 Candidate 5: Downside Risk Logistic Classifier (`Candidate_5_Downside_Risk_Logistic`)
- **Model Type:** Binary Logistic Regression ($C=1.0$).
- **Frozen Artifact Hash:** `7c94ef47c948050fa45650ca47d7e7ce9ccb340f35cb0f46d522ce7bcf1bbfac`.
- **Target Event:** Maximum Adverse Excursion $\text{MAE} < -1.5\%$ ($-0.015$).

| Symbol | Predicted Downside Probability | Realized Interim MAE | Downside Event ($1 = \text{MAE} < -1.5\%$) |
| :--- | :--- | :--- | :--- |
| TCS | 0.971242 | **+0.63%** | **0 (NO DRAWDOWN)** |
| SBIN | 0.955432 | -2.44% | 1 (DRAWDOWN) |
| RELIANCE | 0.931286 | -3.24% | 1 (DRAWDOWN) |
| LT | 0.895067 | -1.83% | 1 (DRAWDOWN) |
| ITC | 0.842294 | -2.30% | 1 (DRAWDOWN) |
| INFY | 0.771712 | -8.19% | 1 (DRAWDOWN) |
| ICICIBANK | 0.676411 | **-0.43%** | **0 (NO DRAWDOWN)** |
| AXISBANK | 0.562643 | -3.16% | 1 (DRAWDOWN) |
| HDFCBANK | 0.561933 | -3.53% | 1 (DRAWDOWN) |
| BHARTIARTL | 0.438289 | **-0.77%** | **0 (NO DRAWDOWN)** |

#### Statistical Evaluation:
- **Interim Brier Score:** $0.2071$.
- **Interim ROC-AUC:** $0.5714$.
- **Realized Drawdown Frequency:** 7 of 10 stocks ($70\%$) breached the $-1.5\%$ drawdown threshold during the 3 sessions.
- **Diagnostic:** Candidate 5 successfully flagged high risk for SBIN, RELIANCE, LT, ITC, and INFY, but assigned high downside probability to TCS ($0.971$), which actually experienced zero drawdown ($+0.63\%\text{ minimum low}$).

---

## 4. Quantitative Rigor & Statistical Qualification

1. **Lack of Statistical Power:**
   A sample of $N=10$ cross-sectional predictions from a single calendar day ($2026-10-19$) has insufficient statistical power to establish predictive efficacy. The observed correlation $p$-value ($p = 0.515$) demonstrates that performance is statistically indistinguishable from random noise.
2. **Cross-Sectional Dependence:**
   The 10 equities are subject to shared market beta ($\beta_{\text{NIFTY}}$) and macroeconomic factors. Treating 10 cross-sectional predictions on a single date as 10 independent observations constitutes a severe pseudoreplication error ($N_{\text{eff}} \approx 1$).
3. **Incomplete Holding Horizon:**
   The 3-day path does not equal a 5-day horizon. Mean reversion, earnings events, or weekend gaps between Day 3 and Day 5 can materially invert performance rankings.
4. **Conclusion:**
   Zero statistical alpha or commercial viability can be inferred from this single, partially matured session. Models remain strictly frozen in `OBSERVATION_ONLY` mode.
