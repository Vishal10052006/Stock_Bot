# STOCK_BOT — PHASE 5.2.12 CANDIDATE PERFORMANCE & EVALUATION

## 1. Executive Summary

This report provides the formal quantitative evaluation of STOCK_BOT's five frozen candidate models across the accumulated prospective observation program.

### Evaluated Population Breakdown
- **Matured Sample**: 50 predictions (Cohort 1: 2026-10-19, matured on 2026-10-27; exactly 10 evaluations per candidate).
- **Pending Sample**: 250 predictions (Cohorts 2–6: 2026-10-21 through 2026-10-27; exactly 50 pending evaluations per candidate awaiting 5-session maturity).
- **Quarantined Exclusions**: 20 predictions (Cohort 0: 2026-10-16; permanently excluded from scoring).

---

## 2. Detailed Performance by Candidate Model

### 2.1 Candidate 1: Five-Day Ridge Regression (`Candidate_1_Ridge_5d`)
- **Architecture**: Ridge Linear Regression ($\alpha=50.0$).
- **Objective**: Continuous forecast of 5-day forward return ($R_{5d}$).
- **Evaluation Metrics**:
  - **Pearson Correlation ($r$)**: **$+0.0501$** ($p = 0.8907$).
  - **Spearman Rank IC ($\rho$)**: **$+0.0182$** ($p = 0.9602$).
  - **Mean Absolute Error (MAE)**: **$229.1\text{ bps}$** ($0.022910$).
  - **Root Mean Squared Error (RMSE)**: **$282.7\text{ bps}$** ($0.028267$).
  - **Directional Accuracy**: **$40.00\%$** ($4/10$ correct signs).
  - **Gross Expectancy (All Signals)**: $-0.07\%$ gross.
  - **Net Expectancy (After $39\text{ bps}$ Friction)**: $-0.46\%$ net.
- **Audit Assessment**: Lacks linear or monotonic predictive power on unseen observations ($p > 0.85$). Failed to capture tail dispersion.

---

### 2.2 Candidate 2: Five-Day Logistic Regression (`Candidate_2_Logistic_5d`)
- **Architecture**: `LogisticRegression()`, $\tau = 0.50$.
- **Objective**: Binary directional classification ($1 \iff R_{5d} > 0$).
- **Evaluation Metrics**:
  - **ROC-AUC**: **$0.4800$** (Sub-random discriminative threshold).
  - **Brier Score Loss**: **$0.2830$**.
  - **Cross-Entropy Log Loss**: **$0.7654$**.
  - **Directional Accuracy**: **$40.00\%$** ($4/10$).
  - **Confusion Matrix**: $\begin{pmatrix} \text{TN}=4 & \text{FP}=1 \\ \text{FN}=5 & \text{TP}=0 \end{pmatrix}$.
  - **Precision**: $0.00\%$, **Recall**: $0.00\%$.
- **Audit Assessment**: Sub-random discriminative power. Produced zero true positive calls.

---

### 2.3 Candidate 3: Five-Day HistGBM Classifier (`Candidate_3_HistGBM_5d`)
- **Architecture**: `HistGradientBoostingClassifier()`, $\tau = 0.50$.
- **Objective**: Binary directional classification ($1 \iff R_{5d} > 0$).
- **Evaluation Metrics**:
  - **ROC-AUC**: **$0.7600$** (Moderate ranking separation).
  - **Brier Score Loss**: **$0.2638$**.
  - **Cross-Entropy Log Loss**: **$0.7266$**.
  - **Directional Accuracy**: **$50.00\%$** ($5/10$).
  - **Confusion Matrix**: $\begin{pmatrix} \text{TN}=0 & \text{FP}=5 \\ \text{FN}=0 & \text{TP}=5 \end{pmatrix}$.
  - **Precision**: $50.00\%$, **Recall**: $100.00\%$.
- **Audit Assessment**: Learned genuine relative probability separation (ROC-AUC $0.7600$), but suffers from systemic bullish probability miscalibration ($p > 0.50$ for all 10 assets), causing $0\%$ specificity.

---

### 2.4 Candidate 4: Family E Relative Strength Ranking
- **Architecture**: Rule-based cross-sectional ranking engine.
- **Objective**: Long top-ranked equity based on 20-day relative strength.
- **Evaluation Metrics**:
  - **Top Selected Asset**: **`TCS`** ($+1.46\%$ gross, $+1.07\%$ net).
  - **Bottom Selected Asset**: **`BHARTIARTL`** ($+5.52\%$ gross, $+5.13\%$ net).
  - **Top-vs-Bottom Long/Short Spread**: $+1.46\% - (+5.52\%) = \mathbf{-4.06\%}$.
  - **Cross-Sectional Spearman Rank Correlation**: $\mathbf{-0.2000}$ ($p = 0.5796$).
  - **Universe Completeness**: $100\%$ ($10/10$ assets present).
- **Audit Assessment**: Generated positive net return on the top-selected stock ($+1.07\%$), but realized negative relative alpha spread ($-4.06\%$) due to the strong momentum breakout in bottom-ranked BHARTIARTL.

---

### 2.5 Candidate 5: Downside Risk Logistic Classifier (`Candidate_5_Downside_Risk_Logistic`)
- **Architecture**: `LogisticRegression()`, $\tau = 0.50$.
- **Objective**: Defensive drawdown classification ($1 \iff \text{MAE}_{5d} < -1.5\%$).
- **Evaluation Metrics**:
  - **ROC-AUC**: **$0.5714$**.
  - **Brier Score Loss**: **$0.2071$**.
  - **Precision**: **$77.78\%$** ($7/9$ flagged assets experienced true drawdowns).
  - **Recall (Sensitivity)**: **$100.00\%$** ($7/7$ actual drawdowns flagged).
  - **False Positive Rate**: $66.67\%$ ($2/3$ non-drawdown assets flagged: ICICIBANK, TCS).
  - **False Negative Rate**: **$0.00\%$** ($0/7$ missed drawdowns).
  - **Defensive Opportunity Cost**: TCS gained $+1.46\%$ despite being flagged as high risk.
- **Audit Assessment**: Robust defensive hedge. Zero tail drawdowns slipped past the filter.

---

## 3. Comprehensive Economic & Portfolio Invariants

| Performance Metric | Candidate 1 (Ridge) | Candidate 2 (Logistic) | Candidate 3 (HistGBM) | Candidate 4 (Family E) | Candidate 5 (Downside Gate) |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **Gross Expectancy** | -0.07% | -0.24% | -0.07% | **+1.46%** | N/A (Risk Gate) |
| **Net Expectancy (Base 39 bps)** | -0.46% | -0.63% | -0.46% | **+1.07%** | N/A (Risk Gate) |
| **Net Expectancy (Stress 60 bps)** | -0.67% | -0.84% | -0.67% | **+0.86%** | N/A (Risk Gate) |
| **Profit Factor** | 0.88 | 0.00 | 0.88 | **$\infty$ (1 win, 0 loss)**| N/A |
| **Maximum Adverse Excursion** | -8.19% | -3.16% | -8.19% | **+0.18%** | N/A |
| **Max Intra-Cohort Drawdown** | -4.86% | -2.84% | -4.86% | **0.00%** | N/A |
| **Sector Allocation (Top Call)** | AXISBANK (Bank) | AXISBANK (Bank) | BHARTIARTL (Tel) | **TCS (IT)** | Defensive Screen |

**Quantitative Conclusion**: While Candidate 4 achieved a positive net return on this single instance, its cross-sectional rank spread was negative ($-4.06\%$). Across all candidates, the matured evidence is statistically insufficient to prove persistent edge.
