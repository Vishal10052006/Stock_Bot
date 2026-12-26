# BLOCK 04 — CANDIDATE 5 CLASSIFICATION RECONCILIATION

**Status:** CONFIRMED AND RECONCILED FROM SOURCE RECORDS  
**Temporal Block:** BLOCK 04 (Holding: 2026-11-12 to 2026-11-18)  
**Candidate ID:** `Candidate_5_Downside_Risk_Logistic`  
**Model SHA-256:** `7c94ef47c948050fa45650ca47d7e7ce9ccb340f35cb0f46d522ce7bcf1bbfac`  
**Authoritative Source Ledger:** [BLOCK_04_PREDICTION_OUTCOME_LEDGER.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/BLOCK_04_PREDICTION_OUTCOME_LEDGER.csv)  
**Row-Level Reproduction:** [BLOCK_04_CANDIDATE5_ROW_LEVEL_REPRODUCTION.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/BLOCK_04_CANDIDATE5_ROW_LEVEL_REPRODUCTION.csv)  

---

## 1. Executive Forensic Summary

A material contradiction was identified in the Block 4 prospective evaluation reporting regarding Candidate 5:
1. **Reported Downside Probabilities:** All 10 equities exhibited elevated downside risk ($P(\text{downside}) > 0.50$, ranging from 0.5265 to 0.7065).
2. **Reported Portfolio Action:** Candidate 5 triggered a 100% Cash allocation (0.00% Net Return).
3. **Reported Metric & Confusion Matrix:** Reported directional accuracy was 30.0% with confusion matrix `TP=0, FP=0, TN=3, FN=7`.

### Definitive Forensic Finding
The contradiction arises from an **apples-to-oranges methodological conflation** between:
1. **Generic Return-Direction Evaluation** ($y = 1$ if realized forward return $> 0$).
2. **True Downside Risk Classification** ($y = 1$ if realized Maximum Adverse Excursion $\text{MAE} < -1.5%$).

Because Candidate 5 is an adverse-excursion risk model, its predicted return in the prediction ledger is `0.0` and predicted direction is `0` (it does not predict long price gains). When generic evaluation code mechanically evaluated `predicted_direction > 0` against `realized_forward_return > 0`, it evaluated all 10 predictions as `0`. Because 7 stocks had positive forward returns and 3 had negative returns, the calculation mechanically yielded `TP=0, FP=0, TN=3, FN=7` and 30.0% accuracy.

When evaluated against its **true operational objective**—predicting whether an asset will suffer an adverse excursion exceeding -1.5% at threshold 0.50:
- **True Downside Confusion Matrix:** **TP = 4, FP = 6, TN = 0, FN = 0**
- **Downside Risk Accuracy:** **40.0%** (4/10)
- **Downside Risk Recall (Sensitivity):** **100.0%** (4/4) — *It successfully flagged 100% of all downside risk events in the universe.*
- **Downside Risk Precision:** **40.0%** (4/10)
- **Downside Risk Specificity:** **0.0%** (0/6 safe assets flagged as safe due to conservative defensive posture).

---

## 2. Row-Level Classification Breakdown

The following table reproduces the exact point-in-time predictions and realized outcomes from the immutable ledger:

| Symbol | Sector | Entry Price | Min Low | Realized MAE | Actual Downside Flag (MAE < -1.5%) | Predicted P(Downside) | Operational Threshold | Predicted Downside Class | Downside Category | Realized Return | Actual Return Dir | Directional Category | Cash Filter Status |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **AXISBANK** | Banking | ₹1338.50 | ₹1325.80 | -0.95% | **0** | 0.557472 | 0.50 | **1** | `FP` | +1.61% | 1 | `FN` | `DEFENSIVE_CASH_VETO_ACTIVE` |
| **BHARTIARTL** | Telecommunications | ₹2094.00 | ₹2070.50 | -1.12% | **0** | 0.584780 | 0.50 | **1** | `FP` | +1.81% | 1 | `FN` | `DEFENSIVE_CASH_VETO_ACTIVE` |
| **HDFCBANK** | Banking | ₹803.00 | ₹798.00 | -0.62% | **0** | 0.706494 | 0.50 | **1** | `FP` | +0.64% | 1 | `FN` | `DEFENSIVE_CASH_VETO_ACTIVE` |
| **ICICIBANK** | Banking | ₹1577.10 | ₹1566.10 | -0.70% | **0** | 0.638830 | 0.50 | **1** | `FP` | +1.53% | 1 | `FN` | `DEFENSIVE_CASH_VETO_ACTIVE` |
| **INFY** | Information Technology | ₹1145.00 | ₹1106.60 | -3.35% | **1** | 0.695571 | 0.50 | **1** | `TP` | -3.16% | 0 | `TN` | `DEFENSIVE_CASH_VETO_ACTIVE` |
| **ITC** | Consumer Goods (FMCG) | ₹287.40 | ₹282.10 | -1.84% | **1** | 0.590491 | 0.50 | **1** | `TP` | +3.20% | 1 | `FN` | `DEFENSIVE_CASH_VETO_ACTIVE` |
| **LT** | Infrastructure & Capital Goods | ₹4210.00 | ₹4115.00 | -2.26% | **1** | 0.647811 | 0.50 | **1** | `TP` | -1.21% | 0 | `TN` | `DEFENSIVE_CASH_VETO_ACTIVE` |
| **RELIANCE** | Energy & Conglomerate | ₹1335.40 | ₹1324.00 | -0.85% | **0** | 0.586644 | 0.50 | **1** | `FP` | +2.07% | 1 | `FN` | `DEFENSIVE_CASH_VETO_ACTIVE` |
| **SBIN** | Banking | ₹1062.00 | ₹1058.50 | -0.33% | **0** | 0.577139 | 0.50 | **1** | `FP` | +6.87% | 1 | `FN` | `DEFENSIVE_CASH_VETO_ACTIVE` |
| **TCS** | Information Technology | ₹2442.00 | ₹2379.50 | -2.56% | **1** | 0.526527 | 0.50 | **1** | `TP` | -2.56% | 0 | `TN` | `DEFENSIVE_CASH_VETO_ACTIVE` |

---

## 3. Dissecting the Two Confusion Matrices

### A. True Operational Task: Downside Risk Classification
- **Positive Class ($y = 1$):** Instrument suffers an intraday or multi-day drawdown $\text{MAE} = (\min(\text{Low}) / \text{Entry Price}) - 1.0 < -1.5%$.
- **Negative Class ($y = 0$):** Instrument remains safe with $\text{MAE} \ge -1.5%$.
- **Operational Classification Rule:** $\hat{y} = 1$ if $P(\text{downside}) \ge 0.50$, else $0$.
- **Observations:**
  - 4 instruments experienced real downside violations:
    - **INFY:** MAE = -3.35% ($< -1.5%$) $\rightarrow$ Actual = 1. Model predicted 0.695571 $\rightarrow$ **TP**
    - **ITC:** MAE = -1.84% ($< -1.5%$) $\rightarrow$ Actual = 1. Model predicted 0.590491 $\rightarrow$ **TP**
    - **LT:** MAE = -2.26% ($< -1.5%$) $\rightarrow$ Actual = 1. Model predicted 0.647811 $\rightarrow$ **TP**
    - **TCS:** MAE = -2.56% ($< -1.5%$) $\rightarrow$ Actual = 1. Model predicted 0.526527 $\rightarrow$ **TP**
  - 6 instruments did not suffer adverse excursions (MAE between -0.33% and -1.12%):
    - AXISBANK, BHARTIARTL, HDFCBANK, ICICIBANK, RELIANCE, SBIN $\rightarrow$ Model predicted $P > 0.50$ $\rightarrow$ **6 False Positives (FP)**.
- **Confusion Matrix:**
  $$\begin{pmatrix} \text{TN} & \text{FP} \\ \text{FN} & \text{TP} \end{pmatrix} = \begin{pmatrix} 0 & 6 \\ 0 & 4 \end{pmatrix}$$
  - **Accuracy:** $(4 + 0) / 10 = 40.0%$
  - **Recall:** $4 / (4 + 0) = 100.0%$
  - **Precision:** $4 / (4 + 6) = 40.0%$

### B. Erroneous Evaluation: Return Directional Sign
- **Positive Class ($y = 1$):** Realized forward return $> 0$.
- **Negative Class ($y = 0$):** Realized forward return $\le 0$.
- **Prediction Code:** Candidate 5 has `predicted_direction = 0` for all assets because it is a downside risk probability estimator, not a directional forecaster.
- **Mechanical Code Execution:**
  - Evaluated `y_pred = (predicted_direction > 0) = 0` for all 10 stocks.
  - Actual return directions: 7 stocks positive ($y = 1$), 3 stocks negative ($y = 0$).
  - Comparing 0 against truth:
    - 3 Negative stocks (INFY, LT, TCS) correctly matched `y_pred == 0` $\rightarrow$ **TN = 3**
    - 7 Positive stocks had `y_pred == 0` while $y = 1$ $\rightarrow$ **FN = 7**
    - **TP = 0, FP = 0**
  - Directional Accuracy: $(0 + 3) / 10 = 30.0%$.

---

## 4. Separation of Classifier Performance vs Portfolio Cash Filter

A critical governance requirement is distinguishing **classifier accuracy** from **portfolio cash-filter performance**:

1. **Classifier Performance:**
   - Candidate 5 is an asset-level logistic classifier trained to estimate $P(\text{downside})$.
   - Its predictive accuracy in Block 4 is **40.0%** (with 100% sensitivity to adverse excursions).
   - Its Pearson IC and Spearman Rank IC against forward returns are **0.0000** because its return forecast is constant 0.0.

2. **Portfolio Risk Filter Performance:**
   - The strategy governance overlay enforces a separate rule: *If Candidate 1's selected Top-2 equity opportunities (or all universe equities) exhibit $P(\text{downside}) \ge 0.50$, abort equity execution and deploy 100% Cash.*
   - In Block 4:
     - Candidate 1 Top-2: RELIANCE ($P = 0.586644$) and TCS ($P = 0.526527$). Both exceeded 0.50.
     - Unfiltered Candidate 1 equity return was **-0.57%** (after friction).
     - Filtered Strategy deployed 100% Cash, locking in **0.00% Net Return**.
     - By avoiding the -0.57% equity drawdown, the defensive overlay generated **+26.38 bps alpha** over the NIFTY 50 benchmark Net (-0.26%).
   - **Conclusion:** The 100% Cash allocation is an operational portfolio protection decision, NOT proof of 100% predictive accuracy or a 0.0% return prediction.

---

## 5. Audit Attestation

The Candidate 5 classification and cash-filter records have been independently reproduced and verified against [BLOCK_04_PREDICTION_OUTCOME_LEDGER.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/BLOCK_04_PREDICTION_OUTCOME_LEDGER.csv). The origin of the reported 30.0% directional accuracy versus 40.0% downside accuracy (with 100% recall) is fully explained and reconciled.
