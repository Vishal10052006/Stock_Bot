# STOCK_BOT — PHASE 5.2.11 CANDIDATE METRIC REPRODUCTION

## 1. Executive Summary

This report documents the independent statistical reproduction of performance and calibration metrics for all five frozen candidate models evaluated on the **2026-10-19** prospective observation cohort ($N=10$ equities, $H=5$ sessions maturing on $2026-10-27$).

All calculations have been independently verified using authoritative scikit-learn and SciPy algorithms against the bit-for-bit settled outcome records.

---

## 2. Candidate 1: Five-Day Ridge Regression (`Candidate_1_Ridge_5d`)

### 2.1 Metric Summary
- **Target Variable ($Y$)**: Realized 5-session forward gross return ($R_{5d} = P_{\text{exit}} / P_{\text{entry}} - 1$).
- **Linear Correlation (Pearson $r$)**: **$+0.0501$** ($p = 0.8907$, two-tailed).
- **Rank Information Coefficient (Spearman $\rho$)**: **$+0.0182$** ($p = 0.9602$, two-tailed).
- **Mean Absolute Error (MAE)**: **$0.022910$** ($229.1\text{ bps}$).
- **Root Mean Squared Error (RMSE)**: **$0.028267$** ($282.7\text{ bps}$).
- **Directional Accuracy**: **$40.00\%$** ($4/10$ assets correctly signed).

### 2.2 Prediction vs Realized Pairs
| Symbol | Predicted 5d Return ($\hat{R}$) | Realized Gross Return ($R_{5d}$) | Realized Net Return ($R_{\text{net}}$) | Absolute Error | Directional Agreement |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **AXISBANK** | +0.005177 | -0.024515 | -0.028415 | 0.029692 | No (Discordant) |
| **BHARTIARTL** | +0.002831 | +0.055247 | +0.051347 | 0.052416 | **Yes (Concordant)** |
| **HDFCBANK** | +0.000424 | -0.044663 | -0.048563 | 0.045087 | No (Discordant) |
| **ICICIBANK** | -0.001864 | +0.004272 | +0.000372 | 0.006136 | No (Discordant) |
| **INFY** | -0.004046 | +0.028566 | +0.024666 | 0.032612 | No (Discordant) |
| **ITC** | -0.006141 | -0.003067 | -0.006967 | 0.003074 | **Yes (Concordant)** |
| **LT** | -0.008147 | +0.000874 | -0.003026 | 0.009021 | No (Discordant) |
| **RELIANCE** | -0.010078 | -0.004825 | -0.008725 | 0.005253 | **Yes (Concordant)** |
| **SBIN** | -0.011942 | -0.029372 | -0.033272 | 0.017430 | **Yes (Concordant)** |
| **TCS** | -0.013745 | +0.014629 | +0.010729 | 0.028374 | No (Discordant) |

**Statistical Audit Finding**: The positive correlation ($r = 0.0501$) is statistically indistinguishable from zero ($p = 0.8907$). The model suffers from severe under-prediction of extreme tail winners (e.g., BHARTIARTL $+5.52\%$ vs predicted $+0.28\%$).

---

## 3. Candidate 2: Five-Day Logistic Regression (`Candidate_2_Logistic_5d`)

### 3.1 Metric Summary
- **Target Variable ($Y$)**: Binary directional sign ($1 \iff R_{5d} > 0$).
- **Positive Class Probability ($p_{\text{up}}$)**: Output of `predict_proba(X)[:, 1]`.
- **Decision Threshold**: $\tau = 0.50$.
- **Brier Score Loss**: **$0.2830$**.
- **Cross-Entropy Log Loss**: **$0.7654$**.
- **Area Under ROC Curve (ROC-AUC)**: **$0.4800$** (Sub-random discrimination).
- **Classification Accuracy**: **$40.00\%$** ($4/10$).
- **Confusion Matrix**:
  $$\begin{pmatrix} \text{TN}=4 & \text{FP}=1 \\ \text{FN}=5 & \text{TP}=0 \end{pmatrix}$$

### 3.2 Audit Inquiries
- **Class Mapping**: Index 0 maps to negative/flat return ($R \le 0$), Index 1 maps to positive return ($R > 0$).
- **Probability Column**: Probability of positive class correctly extracted from column 1.
- **Defect**: With a standard $0.50$ threshold, Candidate 2 predicted negative direction for all stocks except AXISBANK ($p=0.5417$), which actually declined $-2.45\%$. It failed to produce a single true positive.

---

## 4. Candidate 3: Five-Day HistGBM Classifier (`Candidate_3_HistGBM_5d`)

### 4.1 Metric Summary
- **Target Variable ($Y$)**: Binary directional sign ($1 \iff R_{5d} > 0$).
- **Brier Score Loss**: **$0.2638$**.
- **Cross-Entropy Log Loss**: **$0.7266$**.
- **Area Under ROC Curve (ROC-AUC)**: **$0.7600$**.
- **Classification Accuracy**: **$50.00\%$** ($5/10$).
- **Confusion Matrix**:
  $$\begin{pmatrix} \text{TN}=0 & \text{FP}=5 \\ \text{FN}=0 & \text{TP}=5 \end{pmatrix}$$

### 4.2 Reconciling ROC-AUC (0.7600) vs Accuracy (50.00%)
A critical question in quantitative validation is why Candidate 3 achieves a respectable ROC-AUC of **$0.7600$** while its directional classification accuracy is a mediocre **$50.00\%$**:
1. **Pervasive Bullish Bias**: Candidate 3 predicted $p_{\text{up}} > 0.50$ for **all 10 stocks** (probabilities ranged from $0.6045$ on AXISBANK to $0.8170$ on BHARTIARTL).
2. Under the fixed binary cut-off ($\tau = 0.50$), all 10 assets were classified as positive ($\hat{Y} = 1$). Since exactly 5 stocks rose and 5 declined, accuracy was strictly $5/10 = 50\%$, with zero true negatives and 5 false positives.
3. However, **ranking discrimination** across probabilities was effective: The actual rising stocks (BHARTIARTL $0.8170$, INFY $0.7595$, ICICIBANK $0.7408$) received systematically higher predicted probabilities than declining stocks (AXISBANK $0.6045$, SBIN $0.6067$, RELIANCE $0.6107$).
4. This confirms that the underlying tree ensemble has learned informative relative separation, but suffers from probability miscalibration (severe over-optimism).

---

## 5. Candidate 4: Family E Relative Strength Ranking

### 5.1 Metric Summary
- **Selection Metric**: `stock_rel_strength_20d` (20-day asset return relative to NIFTY 50).
- **Ranking Direction**: Higher score indicates superior historical momentum.
- **Top Selected Stock**: **`TCS`** (Rank score = $+0.2228$).
  - Realized Gross Return: $+1.46\%$
  - Realized Net Return: $+1.07\%$
- **Bottom Selected Stock**: **`BHARTIARTL`** (Rank score = $-0.1733$).
  - Realized Gross Return: $+5.52\%$
  - Realized Net Return: $+5.13\%$
- **Top-vs-Bottom Long/Short Spread**: $+1.46\% - (+5.52\%) = \mathbf{-4.06\%}$.
- **Cross-Sectional Spearman Rank Correlation**: $\mathbf{-0.2000}$ ($p = 0.5796$).

### 5.2 Audit Finding
Candidate 4 suffered negative spread return because BHARTIARTL, which entered the cohort with the lowest trailing 20-day relative strength, underwent a mean-reversion breakout during the prospective window, while top-ranked TCS gained more modestly.

---

## 6. Candidate 5: Downside Risk Logistic Classifier (`Candidate_5_Downside_Risk_Logistic`)

### 6.1 Metric Summary
- **Target Event ($Y_{\text{downside}}$)**: Maximum Adverse Excursion $< -1.5\%$ ($\text{MAE}_{5d} < -0.015$).
- **Brier Score Loss**: **$0.2071$**.
- **Area Under ROC Curve (ROC-AUC)**: **$0.5714$**.
- **Precision**: **$77.78\%$** ($7/9$).
- **Recall (Sensitivity)**: **$100.00\%$** ($7/7$).
- **Classification Accuracy**: **$80.00\%$** ($8/10$).
- **Confusion Matrix**:
  $$\begin{pmatrix} \text{TN}=1 & \text{FP}=2 \\ \text{FN}=0 & \text{TP}=7 \end{pmatrix}$$

### 6.2 Audit Finding
Candidate 5 functioned as a robust defensive gate, correctly flagging all 7 stocks that experienced sharp intraday drawdowns. The two false positives (ICICIBANK and TCS) were conservative risk rejections rather than unhedged risk exposure.
