# FINAL_DIRECTIONAL_METRIC_RECONCILIATION.md
# STOCK_BOT — FINAL DIRECTIONAL CONFUSION MATRIX RECONCILIATION

**Auditor:** Independent Quantitative Auditor & Statistical Validation Specialist  
**Evaluation Scope:** Instrument-Block Level Verification of Confusion Matrices for Candidates 1, 2, and 3 across Blocks 1–4 ($N=40$ per Candidate)  
**Status:** Audit Complete & Formally Reconciled  

---

### 1. Executive Summary & Problem Statement

This audit reconciles the conflicting confusion matrix results reported between the previous mathematical reconstruction and the latest probability audit dashboard:

- **Matrix 1 (Previous Mathematical Reconstruction):**
  - C1 (Ridge): $\text{TP} = 17, \text{FP} = 5, \text{FN} = 13, \text{TN} = 5$
  - C2 (Logistic): $\text{TP} = 17, \text{FP} = 4, \text{FN} = 13, \text{TN} = 6$
  - C3 (HistGBM): $\text{TP} = 28, \text{FP} = 10, \text{FN} = 2, \text{TN} = 0$
- **Matrix 2 (Latest Dashboard Transcription):**
  - C1 (Ridge): $\text{TP} = 19, \text{FP} = 7, \text{FN} = 11, \text{TN} = 3$
  - C2 (Logistic): $\text{TP} = 20, \text{FP} = 7, \text{FN} = 10, \text{TN} = 3$
  - C3 (HistGBM): $\text{TP} = 28, \text{FP} = 10, \text{FN} = 2, \text{TN} = 0$

Notice that both matrices yield identical aggregate directional accuracies:
- C1: $(17 + 5)/40 = (19 + 3)/40 = 22/40 = 55.0\%$
- C2: $(17 + 6)/40 = (20 + 3)/40 = 23/40 = 57.5\%$
- C3: $(28 + 0)/40 = 28/40 = 70.0\%$

However, the internal partitioning of positives and negatives differs materially between the two versions.

---

### 2. Root Cause Analysis & Forensic Lineage

An exhaustive instrument-by-instrument forensic trace was performed across the 40 authoritative records on disk (`docs/PHASE5_2_21_OUTCOME_MATURITY_LEDGER.csv`, `docs/PHASE5_2_23_BLOCK3_OUTCOME_LEDGER.csv`, `docs/BLOCK_04_PREDICTION_OUTCOME_LEDGER.csv`):

1. **Prediction Thresholds:**
   - For C1 (Ridge): Positive call occurs when $\hat{r} > 0.0$ (or `predicted_direction == 1`).
     - Across all 40 rows: Predicted Positive $= 22$, Predicted Negative $= 18$.
   - For C2 (Logistic): Positive call occurs when $P(Y=1) > 0.50$ (or `predicted_return > 0.0`, or `predicted_direction == 1`).
     - Across all 40 rows: Predicted Positive $= 21$, Predicted Negative $= 19$.
   - For C3 (HistGBM): Positive call occurs when $P(Y=1) > 0.50$.
     - Across all 40 rows: Predicted Positive $= 38$, Predicted Negative $= 2$.
2. **Ground Truth Labels:**
   - Realized positive return ($r_{5d} > 0.0$):
     - Block 1: 5 positive, 5 negative
     - Block 2: 9 positive, 1 negative
     - Block 3: 9 positive, 1 negative
     - Block 4: 7 positive, 3 negative
     - **Total: 30 Actual Positives ($75.0\%$), 10 Actual Negatives ($25.0\%$)**.
3. **Identification of Matrix 2 Origin:**
   - In Matrix 2, Predicted Positives for C1 was set to $19 + 7 = 26$, and for C2 to $20 + 7 = 27$.
   - **Root Cause:** Matrix 2 was an unsourced manual drafting error in `update_predictive_validation_dashboard_md()` where the author inadvertently transposed numbers from an unmerged draft instead of programmatically reading `docs/PREDICTIVE_CONFUSION_MATRIX_RECONSTRUCTED.csv`.
   - In the actual immutable disk ledgers, C1 has exactly **22 predicted positives** (not 26), and C2 has exactly **21 predicted positives** (not 27).

---

### 3. Reconstructed Instrument-Block Level Evidence

#### Block-by-Block Breakdown for Candidate 1 (Ridge):
- **BLOCK_01 ($N=10$):** $\text{TP} = 1, \text{FP} = 2, \text{FN} = 4, \text{TN} = 3$ (Acc: 4/10)
- **BLOCK_02 ($N=10$):** $\text{TP} = 7, \text{FP} = 0, \text{FN} = 2, \text{TN} = 1$ (Acc: 8/10)
- **BLOCK_03 ($N=10$):** $\text{TP} = 5, \text{FP} = 1, \text{FN} = 4, \text{TN} = 0$ (Acc: 5/10)
- **BLOCK_04 ($N=10$):** $\text{TP} = 4, \text{FP} = 2, \text{FN} = 3, \text{TN} = 1$ (Acc: 5/10)
- **Total C1:** $\mathbf{\text{TP} = 17, \text{FP} = 5, \text{FN} = 13, \text{TN} = 5}$ ($\text{Acc} = 22/40 = 55.0\%$)

#### Block-by-Block Breakdown for Candidate 2 (Logistic):
- **BLOCK_01 ($N=10$):** $\text{TP} = 0, \text{FP} = 1, \text{FN} = 5, \text{TN} = 4$ (Acc: 4/10)
- **BLOCK_02 ($N=10$):** $\text{TP} = 8, \text{FP} = 0, \text{FN} = 1, \text{TN} = 1$ (Acc: 9/10)
- **BLOCK_03 ($N=10$):** $\text{TP} = 6, \text{FP} = 1, \text{FN} = 3, \text{TN} = 0$ (Acc: 6/10)
- **BLOCK_04 ($N=10$):** $\text{TP} = 3, \text{FP} = 2, \text{FN} = 4, \text{TN} = 1$ (Acc: 4/10)
- **Total C2:** $\mathbf{\text{TP} = 17, \text{FP} = 4, \text{FN} = 13, \text{TN} = 6}$ ($\text{Acc} = 23/40 = 57.5\%$)

#### Block-by-Block Breakdown for Candidate 3 (HistGBM):
- **BLOCK_01 ($N=10$):** $\text{TP} = 4, \text{FP} = 5, \text{FN} = 1, \text{TN} = 0$ (Acc: 4/10)
- **BLOCK_02 ($N=10$):** $\text{TP} = 9, \text{FP} = 1, \text{FN} = 0, \text{TN} = 0$ (Acc: 9/10)
- **BLOCK_03 ($N=10$):** $\text{TP} = 9, \text{FP} = 1, \text{FN} = 0, \text{TN} = 0$ (Acc: 9/10)
- **BLOCK_04 ($N=10$):** $\text{TP} = 6, \text{FP} = 3, \text{FN} = 1, \text{TN} = 0$ (Acc: 6/10)
- **Total C3:** $\mathbf{\text{TP} = 28, \text{FP} = 10, \text{FN} = 2, \text{TN} = 0}$ ($\text{Acc} = 28/40 = 70.0\%$)

---

### 4. Authoritative Reconciled Classification Metrics

| Metric | Candidate 1 (Ridge) | Candidate 2 (Logistic) | Candidate 3 (HistGBM) | Determination |
| :--- | :--- | :--- | :--- | :--- |
| **True Positives (TP)** | **17** | **17** | **28** | Verified against disk records |
| **False Positives (FP)** | **5** | **4** | **10** | Verified against disk records |
| **False Negatives (FN)** | **13** | **13** | **2** | Verified against disk records |
| **True Negatives (TN)** | **5** | **6** | **0** | Verified against disk records |
| **Actual Positives ($P$)** | 30 (75.0%) | 30 (75.0%) | 30 (75.0%) | Invariable ground truth |
| **Actual Negatives ($N$)** | 10 (25.0%) | 10 (25.0%) | 10 (25.0%) | Invariable ground truth |
| **Predicted Positives** | **22** (55.0%) | **21** (52.5%) | **38** (95.0%) | Verified against disk records |
| **Predicted Negatives** | **18** (45.0%) | **19** (47.5%) | **2** (5.0%) | Verified against disk records |
| **Directional Accuracy** | **55.0%** (22/40) | **57.5%** (23/40) | **70.0%** (28/40) | Reconciled |
| **Precision** | **77.27%** (17/22) | **80.95%** (17/21) | **73.68%** (28/38) | Reconciled |
| **Recall (Sensitivity)** | **56.67%** (17/30) | **56.67%** (17/30) | **93.33%** (28/30) | Reconciled |
| **Specificity** | **50.00%** (5/10) | **60.00%** (6/10) | **0.00%** (0/10) | Reconciled |
| **Balanced Accuracy** | **53.33%** | **58.33%** | **46.67%** | Reconciled |

---

### 5. Formal Supersession Decision

- **Determination:** Matrix 1 ($\text{C1: } 17, 5, 13, 5$ and $\text{C2: } 17, 4, 13, 6$) is **ACCEPTED AS THE SOLE AUTHORITATIVE SOURCE-BACKED TRUTH**.
- **Supersession Action:** Matrix 2 ($\text{C1: } 19, 7, 11, 3$ and $\text{C2: } 20, 7, 10, 3$) is permanently rejected and superseded as an unsourced manual drafting error.
- All dashboards and summary tables are updated to reflect Matrix 1.
