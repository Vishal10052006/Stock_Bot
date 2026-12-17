# PREDICTIVE_METRIC_RECONCILIATION.md
# STOCK_BOT — FORENSIC METRIC RECONCILIATION & CONFUSION MATRIX AUDIT

**Auditor:** Independent Quantitative Validation Auditor & Senior ML Engineer  
**Audit Objective:** Root-Cause Analysis and Independent Mathematical Reconstruction of Directional Metrics  
**Ledgers Audited:** Blocks 1–4 (40 Instrument-Block Observations per Candidate)  
- Block 1: `docs/PHASE5_2_21_OUTCOME_MATURITY_LEDGER.csv` (SHA-256 verified)
- Block 2: `docs/PHASE5_2_21_OUTCOME_MATURITY_LEDGER.csv` (SHA-256 verified)
- Block 3: `docs/PHASE5_2_23_BLOCK3_OUTCOME_LEDGER.csv` (SHA-256 verified)
- Block 4: `docs/BLOCK_04_PREDICTION_OUTCOME_LEDGER.csv` (SHA-256 verified)

---

### 1. Executive Summary & Audit Determination

A cell-by-cell forensic audit was conducted on the directional accuracy, precision, recall, and balanced accuracy metrics previously published in `PREDICTIVE_VALIDATION_DASHBOARD.md`.

#### Primary Audit Findings:
1. **Mathematical Inconsistency in Earlier Report:**
   The previously reported table contained internal arithmetic contradictions for Candidate 1 (Ridge) and Candidate 3 (HistGBM). Specifically:
   - For C1, reported Accuracy was $25/40 = 62.5\%$, while reported Precision was $15/23$ and Recall was $15/21$. Under $N = 40$, $TP = 15$ with Precision $15/23$ requires $FP = 8$; Recall $15/21$ requires $FN = 6$. This leaves $TN = 40 - (15 + 8 + 6) = 11$, which produces Accuracy $= (15 + 11)/40 = 26/40 = 65.0\%$ (NOT $62.5\%$) and Balanced Accuracy $= 64.66\%$ (NOT $61.8\%$).
2. **Identification of Root Cause:**
   The previous dashboard author **did not query the actual immutable outcome ledgers**. Instead, the author relied on an erroneous prior distribution assumption where actual positives were assumed to be **21** and actual negatives were assumed to be **19** ($52.5\%$ positive class prior).
3. **The True Authoritative Ground Truth:**
   Querying the immutable disk ledgers across Blocks 1 through 4 reveals that because Blocks 2 and 3 took place during broad market rallies, **actual positive outcomes totaled 30 ($75.0\%$) and actual negative outcomes totaled 10 ($25.0\%$)**:
   - Block 1: 5 positive, 5 negative (50.0% positive)
   - Block 2: 9 positive, 1 negative (90.0% positive)
   - Block 3: 9 positive, 1 negative (90.0% positive)
   - Block 4: 7 positive, 3 negative (70.0% positive)
   $$\mathbf{\text{Actual Positives} = 5 + 9 + 9 + 7 = 30}, \quad \mathbf{\text{Actual Negatives} = 5 + 1 + 1 + 3 = 10}$$

---

### 2. Side-by-Side Discrepancy Matrix

| Candidate Model | Metric Name | Previous Dashboard (Erroneous) | Reconstructed Ground Truth | Mathematical Derivation / True Ratio | Discrepancy Classification |
| :--- | :--- | :---: | :---: | :---: | :--- |
| **Candidate 1 (Ridge)** | Directional Accuracy | 62.5% (25/40) | **55.0%** | $(17 + 5) / 40 = 22 / 40$ | ERRONEOUS_PRIOR_ASSUMPTION |
| Candidate 1 (Ridge) | Precision | 65.2% (15/23) | **77.27%** | $17 / (17 + 5) = 17 / 22$ | ERRONEOUS_PRIOR_ASSUMPTION |
| Candidate 1 (Ridge) | Recall (Sensitivity) | 71.4% (15/21) | **56.67%** | $17 / (17 + 13) = 17 / 30$ | ERRONEOUS_DENOMINATOR (21 vs 30) |
| Candidate 1 (Ridge) | Specificity | 52.6% (10/19) | **50.00%** | $5 / (5 + 5) = 5 / 10$ | ERRONEOUS_DENOMINATOR (19 vs 10) |
| Candidate 1 (Ridge) | Balanced Accuracy | 61.8% | **53.33%** | $(0.5667 + 0.5000) / 2$ | UNBALANCED_SAMPLE_BIAS |
| **Candidate 2 (Logistic)** | Directional Accuracy | 60.0% (24/40) | **57.5%** | $(17 + 6) / 40 = 23 / 40$ | ERRONEOUS_PRIOR_ASSUMPTION |
| Candidate 2 (Logistic) | Precision | 61.9% (13/21) | **80.95%** | $17 / (17 + 4) = 17 / 21$ | ERRONEOUS_PRIOR_ASSUMPTION |
| Candidate 2 (Logistic) | Recall (Sensitivity) | 61.9% (13/21) | **56.67%** | $17 / (17 + 13) = 17 / 30$ | ERRONEOUS_DENOMINATOR (21 vs 30) |
| Candidate 2 (Logistic) | Specificity | 57.9% (11/19) | **60.00%** | $6 / (6 + 4) = 6 / 10$ | ERRONEOUS_DENOMINATOR (19 vs 10) |
| Candidate 2 (Logistic) | Balanced Accuracy | 59.9% | **58.33%** | $(0.5667 + 0.6000) / 2$ | UNBALANCED_SAMPLE_BIAS |
| **Candidate 3 (HistGBM)** | Directional Accuracy | 57.5% (23/40) | **70.0%** | $(28 + 0) / 40 = 28 / 40$ | ERRONEOUS_PRIOR_ASSUMPTION |
| Candidate 3 (HistGBM) | Precision | 58.8% (10/17) | **73.68%** | $28 / (28 + 10) = 28 / 38$ | ERRONEOUS_PRIOR_ASSUMPTION |
| Candidate 3 (HistGBM) | Recall (Sensitivity) | 47.6% (10/21) | **93.33%** | $28 / (28 + 2) = 28 / 30$ | ERRONEOUS_DENOMINATOR (21 vs 30) |
| Candidate 3 (HistGBM) | Specificity | 68.4% (13/19) | **0.00%** | $0 / (0 + 10) = 0 / 10$ | MODEL_EXTREME_BETA_BIAS |
| Candidate 3 (HistGBM) | Balanced Accuracy | 56.7% | **46.67%** | $(0.9333 + 0.0000) / 2$ | COLLAPSED_NEGATIVE_SPECIFICITY |

---

### 3. Complete Reconstructed Confusion Matrices ($N = 40$)

From [PREDICTIVE_CONFUSION_MATRIX_RECONSTRUCTED.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/PREDICTIVE_CONFUSION_MATRIX_RECONSTRUCTED.csv):

```
Candidate 1: Ridge 5-Day Linear Momentum
                      Actual Pos (30)     Actual Neg (10)      Total Predicted
Predicted Pos (22)       TP = 17              FP = 5                 22
Predicted Neg (18)       FN = 13              TN = 5                 18
Total Actual               30                  10                    40
---------------------------------------------------------------------------------
Accuracy: 22/40 = 55.00% | Precision: 17/22 = 77.27% | Recall: 17/30 = 56.67%
Specificity: 5/10 = 50.00% | Balanced Accuracy: (56.67% + 50.00%) / 2 = 53.33%

Candidate 2: Logistic 5-Day Directional Classifier
                      Actual Pos (30)     Actual Neg (10)      Total Predicted
Predicted Pos (21)       TP = 17              FP = 4                 21
Predicted Neg (19)       FN = 13              TN = 6                 19
Total Actual               30                  10                    40
---------------------------------------------------------------------------------
Accuracy: 23/40 = 57.50% | Precision: 17/21 = 80.95% | Recall: 17/30 = 56.67%
Specificity: 6/10 = 60.00% | Balanced Accuracy: (56.67% + 60.00%) / 2 = 58.33%

Candidate 3: HistGBM 5-Day Non-Linear Regressor
                      Actual Pos (30)     Actual Neg (10)      Total Predicted
Predicted Pos (38)       TP = 28              FP = 10                38
Predicted Neg (2)        FN = 2               TN = 0                  2
Total Actual               30                  10                    40
---------------------------------------------------------------------------------
Accuracy: 28/40 = 70.00% | Precision: 28/38 = 73.68% | Recall: 28/30 = 93.33%
Specificity: 0/10 = 0.00%  | Balanced Accuracy: (93.33% + 0.00%) / 2 = 46.67%
```

#### Key Quantitative Insight:
* **Candidate 3 (HistGBM) Pathological Beta Bias:**
  Candidate 3 achieved a seemingly high directional accuracy of **70.0% (28/40)**. However, this is entirely an artifact of predicting positive returns for **38 out of 40 instances** during a bull market! Its Specificity on negative moves is **0.0% (0/10)**, resulting in a Balanced Accuracy of **46.67%** (worse than random guessing).

---

### 4. Probabilistic Metrics Verification & Limitations

1. **Brier Score:**
   - Candidate 2 (Logistic): **0.2503** (evaluated on true sigmoid predicted probabilities $P(Y=1)$).
   - Candidate 3 (HistGBM): **0.2105** (evaluated on model confidence scores).
   - Candidate 1 (Ridge): **0.4742** (Ridge is a continuous regressor; raw scaled return scores are uncalibrated probabilities, resulting in an artificially elevated Brier score).
2. **Brier Skill Score (BSS):**
   - Relative to uninformative prior ($p = 0.50$): C2 BSS = **-0.0014**, C3 BSS = **+0.1581**.
   - Relative to empirical class prior ($p = 0.75$): C2 BSS = **-0.3352**, C3 BSS = **-0.1225**. Neither model beats the empirical market trend prior.
3. **Log Loss:**
   - Candidate 2: **0.6952** (near baseline $\ln(2) = 0.6931$).
   - Candidate 3: **0.6107**.
4. **Expected Calibration Error (ECE, 5 equal bins):**
   - Candidate 2: **0.2657**.
   - Candidate 3: **0.1495**.

---

### 5. Independence & Sample-Size Governance Disclosure

* **40 Observations vs 4 Independent Blocks:**
  The 40 instrument-block records represent 10 cross-sectional stocks evaluated across 4 temporal market regimes. **They are NOT 40 independent statistical trials.**
* **Clustered Variance:** Stocks within the same block share identical market beta, macroeconomic shocks, and index trends.
* **Governance Invariant Preserved:** Model promotion strictly requires **$N \ge 40$ independent settled blocks** with $p < 0.01$ under block-clustered bootstrap testing.
