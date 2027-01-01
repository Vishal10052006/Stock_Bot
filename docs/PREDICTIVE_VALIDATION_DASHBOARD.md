# PREDICTIVE_VALIDATION_DASHBOARD.md
# STOCK_BOT — AUTHORITATIVE PREDICTIVE VALIDATION DASHBOARD

**System State:** BLOCK_05 AWAITING MATURITY (4 of 40 Settled Blocks = 10.0% Progress)  
**Verification Scope:** Fully Reconciled Performance, Directional, and Calibration Series Across Blocks 1–4 ($N=40$ Instrument-Block Instances per Candidate)  
**Governance Lock:** `STOCK_BOT_LIVE_BROKER_ENABLED=false` | Zero Live Broker Orders | Model Promotion Blocked  

---

### 1. Authoritative Directional Confusion Matrix & Classification Metrics

Every denominator and ratio reflects the immutable ground truth across Blocks 1–4: **30 Actual Positives ($75.0\%$) and 10 Actual Negatives ($25.0\%$)** (Downside: 21 events / 19 non-events).

| Metric | Candidate 1 (Ridge) | Candidate 2 (Logistic) | Candidate 3 (HistGBM) | Candidate 4 (Family E) | Candidate 5 (Downside Gate)* | Filtered Strategy (C1 + C5) |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Model Type** | Continuous Regressor | Directional Classifier | Probabilistic Classifier | Relative Strength Rank | Adverse Excursion Classifier | Composite Policy |
| **True Positives (TP)** | **17** | **17** | **28** | **13** | **14** | **17** |
| **False Positives (FP)** | **5** | **4** | **10** | **7** | **7** | **5** |
| **False Negatives (FN)** | **13** | **13** | **2** | **17** | **7** | **13** |
| **True Negatives (TN)** | **5** | **6** | **0** | **3** | **12** | **5** |
| **Total Observations ($N$)** | 40 | 40 | 40 | 40 | 40 | 40 |
| **Actual Positives ($P$)** | 30 (75.0%) | 30 (75.0%) | 30 (75.0%) | 30 (75.0%) | 21 (52.5%)* | 30 (75.0%) |
| **Actual Negatives ($N$)** | 10 (25.0%) | 10 (25.0%) | 10 (25.0%) | 10 (25.0%) | 19 (47.5%)* | 10 (25.0%) |
| **Predicted Positives** | **22** | **21** | **38** | **20** | **21** | **22** |
| **Predicted Negatives** | **18** | **19** | **2** | **20** | **19** | **18** |
| **Directional Accuracy** | **55.0%** (22/40) | **57.5%** (23/40) | **70.0%** (28/40) | **40.0%** (16/40) | **65.0%** (26/40) | **55.0%** (22/40) |
| **Precision** | **77.27%** (17/22) | **80.95%** (17/21) | **73.68%** (28/38) | **65.00%** (13/20) | **66.67%** (14/21) | **77.27%** (17/22) |
| **Recall (Sensitivity)** | **56.67%** (17/30) | **56.67%** (17/30) | **93.33%** (28/30) | **43.33%** (13/30) | **66.67%** (14/21) | **56.67%** (17/30) |
| **Specificity** | **50.00%** (5/10) | **60.00%** (6/10) | **0.00%** (0/10) | **30.00%** (3/10) | **63.16%** (12/19) | **50.00%** (5/10) |
| **Balanced Accuracy** | **53.33%** | **58.33%** | **46.67%** | **36.67%** | **64.91%** | **53.33%** |

*\*Note: Candidate 5 targets adverse excursion events ($P(\text{MAE} < -1.5\%)$). Ground truth: 21 downside events and 19 non-events.*

---

### 2. Probabilistic Calibration & Continuous Metric Registry

Non-probabilistic architectures (continuous regressors and rule-based rankers) are formally classified as **`NOT_APPLICABLE`** for probability scoring rules.

| Evaluation Metric | Candidate 1 (Ridge) | Candidate 2 (Logistic) | Candidate 3 (HistGBM) | Candidate 4 (Family E) | Candidate 5 (Downside Gate) | Filtered Strategy (C1 + C5) |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Output Space** | Continuous $\hat{r} \in \mathbb{R}$ | Sigmoid $P \in [0, 1]$ | Sigmoid $P \in [0, 1]$ | Ordinal Score $\in \mathbb{R}$ | Sigmoid $P \in [0, 1]$ | Composite Selection Policy |
| **Probabilistic Status** | **NOT_APPLICABLE** | **VERIFIED_PROBABILISTIC** | **VERIFIED_PROBABILISTIC** | **NOT_APPLICABLE** | **VERIFIED_PROBABILISTIC** | **NOT_APPLICABLE** |
| **Brier Score** | `NOT_APPLICABLE` | **0.2503** | **0.2105** | `NOT_APPLICABLE` | **0.2407** | `NOT_APPLICABLE` |
| **BSS vs Neutral ($p=0.50$)** | `NOT_APPLICABLE` | -0.12% | +15.80% | `NOT_APPLICABLE` | +3.72% | `NOT_APPLICABLE` |
| **BSS vs Prospective Training** | `NOT_APPLICABLE` | -5.70% | +11.11% | `NOT_APPLICABLE` | +5.24% (vs 0.2540) | `NOT_APPLICABLE` |
| **BSS vs Prospective Expanding**| `NOT_APPLICABLE` | -18.46% | +0.38% | `NOT_APPLICABLE` | **+14.17%** (vs 0.2804) | `NOT_APPLICABLE` |
| **Log Loss** | `NOT_APPLICABLE` | **0.6952** | **0.6107** | `NOT_APPLICABLE` | **0.6961** | `NOT_APPLICABLE` |
| **5-Bin ECE** | `NOT_APPLICABLE` | **0.2657** | **0.1495** | `NOT_APPLICABLE` | **0.1149** (Small-N Disclosed) | `NOT_APPLICABLE` |
| **Continuous RMSE** | **0.045526** (4.55%) | `NOT_APPLICABLE` | `NOT_APPLICABLE` | `NOT_APPLICABLE` | `NOT_APPLICABLE` | `NOT_APPLICABLE` |
| **Continuous MAE** | **0.035445** (3.54%) | `NOT_APPLICABLE` | `NOT_APPLICABLE` | `NOT_APPLICABLE` | `NOT_APPLICABLE` | `NOT_APPLICABLE` |
| **Continuous $R^2$** | **-0.348339** | `NOT_APPLICABLE` | `NOT_APPLICABLE` | `NOT_APPLICABLE` | `NOT_APPLICABLE` | `NOT_APPLICABLE` |
| **Spearman Rank IC (Pooled)** | **+0.3737** (Descriptive)* | `NOT_APPLICABLE` | `NOT_APPLICABLE` | `NOT_APPLICABLE` | `NOT_APPLICABLE` | `NOT_APPLICABLE` |
| **Block-Aware Rank IC Test** | **Mean: +0.1212 ($p=0.2647$)**| `NOT_APPLICABLE` | `NOT_APPLICABLE` | `NOT_APPLICABLE` | `NOT_APPLICABLE` | `NOT_APPLICABLE` |
| **Inference Determination** | **INSUFFICIENT_INDEPENDENT_BLOCKS** | `NOT_APPLICABLE` | `NOT_APPLICABLE` | `NOT_APPLICABLE` | `NOT_APPLICABLE` | `NOT_APPLICABLE` |
| **Cumulative Net Return (TWR)**| **+14.01%** | **-0.29%** | **+16.48%** | **-6.68%** | **+8.46%** | **+14.43% (Def A) / +14.66% (Def B)** |

*\*Note: Pooled p-value (0.0175) violates independence. Cluster t-test yields p = 0.2647 (INSUFFICIENT_INDEPENDENT_BLOCKS).*

---

### 3. Reconciled Architectural Takeaways

1. **Candidate 1 Return & Inference Separation:**
   Candidate 1 achieved $+14.01\%$ cumulative net return across Blocks 1–4. The previous dashboard conflation of $+14.43\%$ is resolved: Candidate 1 lost $-0.57\%$ in Block 4, whereas the Filtered Strategy held cash ($0.00\%$), achieving $+14.43\%$ (Def A). Its pooled Rank IC of $+0.3737$ represents an empirical description, but block-aware cluster testing ($p = 0.2647$) confirms `INSUFFICIENT_INDEPENDENT_BLOCKS` for statistical significance claims.
2. **Candidate 3 Pathology:**
   Candidate 3's high nominal accuracy ($70.0\%$) is driven entirely by upward drift during bull blocks (38/40 positive calls, specificity $= 0.0\%$). Balanced accuracy is $46.67\%$, worse than a neutral coin toss.
3. **Candidate 5 Downside Skill & Uncertainty:**
   Candidate 5 outperforms prospective adverse excursion baselines (+5.24% vs training, +14.17% vs expanding). However, small-sample analysis (Bin [0.8, 1.0] 95% CI: $[0.4213, 0.9964]$) requires that calibration is reported with uncertainty disclosures.
