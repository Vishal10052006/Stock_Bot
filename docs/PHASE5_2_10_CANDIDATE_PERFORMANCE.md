# PHASE 5.2.10: FINAL CANDIDATE PERFORMANCE & EVALUATION

**Date:** 2026-11-15  
**Auditor:** Senior Quantitative Researcher & Model Validation Engineer  
**Operational Authority:** `OBSERVATION_ONLY`  
**Evaluation Cohort:** `2026-10-19` (50 Predictions across 10 Equities)  
**Holding Horizon:** Full 5-Trading-Session Horizon (`2026-10-19` Close to `2026-10-27` Close)

---

## 1. Executive Summary

With the authentic recovery of market data for Sessions T+4 (`2026-10-26`) and T+5 (`2026-10-27`), this report presents the **final five-trading-session evaluation** for all five frozen candidate models.

In addition, this report contrasts the finalized 5-session outcomes against the interim 3-session path reported in Phase 5.2.9, illustrating why completing the pre-registered holding horizon is essential to avoid premature conclusions.

---

## 2. Realized Five-Day Trajectory (10 Certified Securities)

| Symbol | Sector | Entry Close (2026-10-19) | Day 3 Close (2026-10-23) | Interim Return ($R_{3d}$) | Exit Close (2026-10-27) | Realized Gross Return ($R_{5d}$) | Realized Net Return ($R_{\text{net}}$) | Realized $\text{MAE}_{5d}$ | Downside Event ($1 = \text{MAE} < -1.5\%$) |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **BHARTIARTL** | Telecom | 1,875.20 | 1,892.10 | +0.90% | 1,978.80 | **+5.52%** | **+5.13%** | -0.77% | 0 (No Drawdown) |
| **INFY** | IT | 1,130.70 | 1,153.80 | +2.04% | 1,163.00 | **+2.86%** | **+2.47%** | -8.19% | 1 (Drawdown) |
| **TCS** | IT | 2,460.90 | 2,530.00 | +2.81% | 2,496.90 | **+1.46%** | **+1.07%** | +0.18% | 0 (No Drawdown) |
| **ICICIBANK** | Banking | 1,381.00 | 1,394.20 | +0.96% | 1,386.90 | **+0.43%** | **+0.04%** | -0.43% | 0 (No Drawdown) |
| **LT** | Industrials | 3,661.90 | 3,647.00 | -0.41% | 3,665.10 | **+0.09%** | **-0.30%** | -1.83% | 1 (Drawdown) |
| **ITC** | FMCG | 260.80 | 257.90 | -1.11% | 260.00 | **-0.31%** | **-0.70%** | -2.49% | 1 (Drawdown) |
| **RELIANCE** | Energy | 1,202.00 | 1,190.00 | -1.00% | 1,196.20 | **-0.48%** | **-0.87%** | -3.24% | 1 (Drawdown) |
| **AXISBANK** | Banking | 1,236.00 | 1,217.50 | -1.50% | 1,205.70 | **-2.45%** | **-2.84%** | -3.16% | 1 (Drawdown) |
| **SBIN** | Banking | 973.70 | 958.60 | -1.55% | 945.10 | **-2.94%** | **-3.33%** | -3.11% | 1 (Drawdown) |
| **HDFCBANK** | Banking | 712.00 | 692.80 | -2.70% | 680.20 | **-4.47%** | **-4.86%** | -4.68% | 1 (Drawdown) |

---

## 3. Candidate-by-Candidate Performance Breakdown

### 3.1 Candidate 1: Five-Day Ridge Regression (`Candidate_1_Ridge_5d`)
- **Model Architecture:** Ridge Linear Regression ($\alpha=50.0$).
- **Output:** Continuous predicted 5-day return ($\hat{R}$).

| Symbol | Predicted 5d Return ($\hat{R}$) | Realized 5d Return ($R_{5d}$) | Realized Net Return ($R_{\text{net}}$) | Final Prediction Error ($R_{5d} - \hat{R}$) |
| :--- | :--- | :--- | :--- | :--- |
| AXISBANK | +0.005177 (+0.52%) | -2.45% | -2.84% | -2.97% |
| BHARTIARTL | +0.002831 (+0.28%) | +5.52% | +5.13% | +5.24% |
| HDFCBANK | +0.000424 (+0.04%) | -4.47% | -4.86% | -4.51% |
| ICICIBANK | -0.001864 (-0.19%) | +0.43% | +0.04% | +0.61% |
| INFY | -0.004046 (-0.40%) | +2.86% | +2.47% | +3.26% |
| ITC | -0.006141 (-0.61%) | -0.31% | -0.70% | +0.31% |
| LT | -0.008147 (-0.81%) | +0.09% | -0.30% | +0.90% |
| RELIANCE | -0.010078 (-1.01%) | -0.48% | -0.87% | +0.52% |
| SBIN | -0.011942 (-1.19%) | -2.94% | -3.33% | -1.74% |
| TCS | -0.013745 (-1.37%) | +1.46% | +1.07% | +2.84% |

#### Final Evaluation Metrics:
- **Pearson Correlation ($r$):** $+0.0501$ ($p = 0.8907$, not statistically significant).
- **Spearman Rank IC:** $+0.0182$ ($p = 0.9602$, not statistically significant).
- **MAE:** $0.0229$ ($229.1\text{ bps}$).
- **RMSE:** $0.0283$ ($282.7\text{ bps}$).
- **Directional Accuracy:** $40.00\%$ (4 of 10 directions correct).

---

### 3.2 Candidate 2: Five-Day Logistic Regression (`Candidate_2_Logistic_5d`)
- **Model Architecture:** Regularized Logistic Regression ($C=1.0$).
- **Output:** Probability of positive return $\hat{P}(R_{5d} > 0)$. Direction threshold $= 0.5$.

| Symbol | Predicted Prob $\hat{P}$ | Direction ($\hat{P} > 0.5$) | Realized 5d Return Sign | Final Direction Match |
| :--- | :--- | :--- | :--- | :--- |
| AXISBANK | 0.541679 | **1 (LONG)** | Negative ($-2.45\%$) | **MISMATCH (0)** |
| BHARTIARTL | 0.472751 | 0 (SHORT/FLAT) | Positive ($+5.52\%$) | MISMATCH (0) |
| HDFCBANK | 0.438729 | 0 (SHORT/FLAT) | Negative ($-4.47\%$) | **MATCH (1)** |
| ICICIBANK | 0.406163 | 0 (SHORT/FLAT) | Positive ($+0.43\%$) | MISMATCH (0) |
| INFY | 0.375112 | 0 (SHORT/FLAT) | Positive ($+2.86\%$) | MISMATCH (0) |
| ITC | 0.334702 | 0 (SHORT/FLAT) | Negative ($-0.31\%$) | **MATCH (1)** |
| LT | 0.307252 | 0 (SHORT/FLAT) | Positive ($+0.09\%$) | MISMATCH (0) |
| RELIANCE | 0.281430 | 0 (SHORT/FLAT) | Negative ($-0.48\%$) | **MATCH (1)** |
| SBIN | 0.257219 | 0 (SHORT/FLAT) | Negative ($-2.94\%$) | **MATCH (1)** |
| TCS | 0.234592 | 0 (SHORT/FLAT) | Positive ($+1.46\%$) | MISMATCH (0) |

#### Final Evaluation Metrics:
- **Directional Accuracy:** $40.00\%$ (4 of 10).
- **Brier Score:** $0.2830$.
- **Log Loss:** $0.7654$.
- **ROC-AUC:** $0.4800$.
- **Confusion Matrix:** True Negative $= 4$, False Positive $= 1$, False Negative $= 5$, True Positive $= 0$.

---

### 3.3 Candidate 3: HistGradientBoosting Classifier (`Candidate_3_HistGBM_5d`)
- **Model Architecture:** Histogram Gradient Boosting Tree ($M=100$, min samples leaf $=30$).
- **Output:** Probability of positive return $\hat{P}(R_{5d} > 0)$. Direction threshold $= 0.5$.

| Symbol | Predicted Prob $\hat{P}$ | Direction ($\hat{P} > 0.5$) | Realized 5d Return Sign | Final Direction Match |
| :--- | :--- | :--- | :--- | :--- |
| BHARTIARTL | 0.816963 | **1** | Positive ($+5.52\%$) | **MATCH (1)** |
| HDFCBANK | 0.811570 | **1** | Negative ($-4.47\%$) | MISMATCH (0) |
| INFY | 0.759525 | **1** | Positive ($+2.86\%$) | **MATCH (1)** |
| ICICIBANK | 0.740756 | **1** | Positive ($+0.43\%$) | **MATCH (1)** |
| ITC | 0.674381 | **1** | Negative ($-0.31\%$) | MISMATCH (0) |
| LT | 0.641421 | **1** | Positive ($+0.09\%$) | **MATCH (1)** |
| TCS | 0.637914 | **1** | Positive ($+1.46\%$) | **MATCH (1)** |
| RELIANCE | 0.610732 | **1** | Negative ($-0.48\%$) | MISMATCH (0) |
| SBIN | 0.606703 | **1** | Negative ($-2.94\%$) | MISMATCH (0) |
| AXISBANK | 0.604526 | **1** | Negative ($-2.45\%$) | MISMATCH (0) |

#### Final Evaluation Metrics:
- **Directional Accuracy:** $50.00\%$ (5 of 10).
- **Brier Score:** $0.2638$.
- **Log Loss:** $0.7266$.
- **ROC-AUC:** $0.7600$.
- **Confusion Matrix:** True Negative $= 0$, False Positive $= 5$, False Negative $= 0$, True Positive $= 5$.

---

### 3.4 Candidate 4: Family E Relative Strength Selector (`Candidate_4_Family_E_Rel_Strength`)
- **Model Architecture:** Cross-sectional 20-day momentum ranking (`TOP_STOCK_DAILY`).
- **Complete Universe Requirement:** 10 equities (100% satisfied).

| Rank | Symbol | 20-Day Relative Strength | Selection Status | Realized 5d Gross Return | Realized 5d Net Return |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **1 (TOP)** | **TCS** | **+0.222772** | **SELECTED (LONG)** | **+1.4629%** | **+1.0729%** |
| 2 | SBIN | +0.173267 | Unselected | -2.9373% | -3.3273% |
| 3 | RELIANCE | +0.123762 | Unselected | -0.4825% | -0.8725% |
| 4 | LT | +0.074257 | Unselected | +0.0874% | -0.3026% |
| 5 | ITC | +0.024752 | Unselected | -0.3067% | -0.6967% |
| 6 | AXISBANK | -0.003573 | Unselected | -2.4515% | -2.8415% |
| 7 | INFY | -0.024752 | Unselected | +2.8566% | +2.4666% |
| 8 | ICICIBANK | -0.074257 | Unselected | +0.4272% | +0.0372% |
| 9 | HDFCBANK | -0.123762 | Unselected | -4.4663% | -4.8563% |
| 10 (BOTTOM) | BHARTIARTL | -0.173267 | Bottom Stock | +5.5247% | +5.1347% |

#### Final Evaluation Metrics:
- **Selected Long Stock:** TCS ($+1.4629\%$ gross, $+1.0729\%$ net after 39 bps friction).
- **Top vs Bottom Spread:** $\text{TCS } (+1.46\%) - \text{BHARTIARTL } (+5.52\%) = \mathbf{-4.06\%}$.
- **Spearman Rank Correlation:** $-0.2000$ ($p = 0.5796$).
- **Observation:** While TCS generated positive absolute net return ($+1.07\%$), the bottom-ranked stock (BHARTIARTL) experienced a massive late-horizon rally between Day 3 and Day 5, rising from $+0.90\%$ to $+5.52\%$, causing a negative cross-sectional spread.

---

### 3.5 Candidate 5: Downside Risk Logistic Classifier (`Candidate_5_Downside_Risk_Logistic`)
- **Model Architecture:** Logistic Regression ($C=1.0$).
- **Target Event:** Maximum Adverse Excursion $\text{MAE}_{5d} < -1.5\%$ ($-0.015$).

| Symbol | Predicted Downside Prob | Realized 5d MAE | Downside Event ($1 = \text{MAE} < -1.5\%$) |
| :--- | :--- | :--- | :--- |
| TCS | 0.971242 | **+0.18%** | **0 (NO DRAWDOWN)** |
| SBIN | 0.955432 | -3.11% | 1 (DRAWDOWN) |
| RELIANCE | 0.931286 | -3.24% | 1 (DRAWDOWN) |
| LT | 0.895067 | -1.83% | 1 (DRAWDOWN) |
| ITC | 0.842294 | -2.49% | 1 (DRAWDOWN) |
| INFY | 0.771712 | -8.19% | 1 (DRAWDOWN) |
| ICICIBANK | 0.676411 | **-0.43%** | **0 (NO DRAWDOWN)** |
| AXISBANK | 0.562643 | -3.16% | 1 (DRAWDOWN) |
| HDFCBANK | 0.561933 | -4.68% | 1 (DRAWDOWN) |
| BHARTIARTL | 0.438289 | **-0.77%** | **0 (NO DRAWDOWN)** |

#### Final Evaluation Metrics:
- **Brier Score:** $0.2071$.
- **ROC-AUC:** $0.5714$.
- **Precision:** $77.78\%$ (7 true drawdowns out of 9 predicted).
- **Recall:** $100.00\%$ (detected 7 of 7 true drawdown events across the horizon).
- **Confusion Matrix:** True Negative $= 1$, False Positive $= 2$, False Negative $= 0$, True Positive $= 7$.

---

## 4. Interim (3-Day) versus Final (5-Day) Trajectory Shift

The table below contrasts the 3-day path against the final 5-day outcome:

| Symbol | Day 3 Path Return ($R_{3d}$) | Day 5 Final Return ($R_{5d}$) | Trajectory Shift | Explanation |
| :--- | :--- | :--- | :--- | :--- |
| BHARTIARTL | +0.90% | **+5.52%** | **+4.62% Rally** | Large breakout on Session T+5 (volume 13M shares). |
| TCS | +2.81% | **+1.46%** | **-1.35% Pullback** | Modest profit taking on Sessions T+4 and T+5. |
| INFY | +2.04% | **+2.86%** | **+0.82% Gain** | Sustained institutional IT accumulation. |
| HDFCBANK | -2.70% | **-4.47%** | **-1.77% Decline** | Banking weakness deepened through Day 5. |
| SBIN | -1.55% | **-2.94%** | **-1.39% Decline** | Continuation of private and PSU banking sell-off. |

> [!IMPORTANT]
> This comparison demonstrates why evaluating models prematurely introduces severe path-dependent bias. A 3-day look suggested TCS was the runaway top performer and BHARTIARTL was mediocre; by Day 5, BHARTIARTL had outperformed TCS by nearly 400 bps. Completing the full pre-registered horizon is essential for empirical truth.

---

## 5. Statistical Rigor Notice

1. **Pseudoreplication:** 10 cross-sectional predictions on a single calendar date do not constitute 10 independent degrees of freedom ($N_{\text{eff}} \approx 1$).
2. **Statistical Noise:** All correlation and discrimination $p$-values are non-significant ($p > 0.50$).
3. **Observation Accumulation Gate:** Under Phase 5.1/5.2 governance, at least $\ge 100$ independent forward trades across multi-regime sessions are required before assessing alpha viability. Current completed forward trades $= 50$ (from 1 session).
4. **Mandate:** Models remain strictly frozen. Zero model promotion or live broker activation is authorized.
