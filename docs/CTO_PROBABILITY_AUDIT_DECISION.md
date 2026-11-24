# CTO_PROBABILITY_AUDIT_DECISION.md
# STOCK_BOT — CTO EXECUTIVE AUDIT DECISION: PROBABILITY FORECAST VALIDITY

**Date:** 2026-11-21T09:30:00+05:30  
**Authority:** Chief Technology Officer & Head of Quantitative Model Validation  
**Audit Evaluation:** Probability Metric Validity, Output Classification, and Baseline Formulation across Blocks 1–4  

---

### EXECUTIVE DETERMINATION

**DECISION:** `PROBABILITY_METRICS_VERIFIED_WITH_LIMITATIONS`

#### Formal Findings & Limitations:
1. **Model Output Categorization Verified:**
   - **Candidate 1 (Ridge):** Verified as a continuous regressor. Probability metrics are formally declared **`NOT_APPLICABLE`** and disallowed. Evaluated strictly via continuous error metrics and Spearman Rank IC (+0.3737, $p=0.0175$).
   - **Candidate 2 (Logistic):** Verified as a legitimate binary directional probability classifier ($P \\in [0, 1]$). Brier Score = 0.2503, Log Loss = 0.6952, ECE = 0.2657.
   - **Candidate 3 (HistGBM):** Verified as a `HistGradientBoostingClassifier` with legitimate probability output ($P \\in [0, 1]$). Brier Score = 0.2105, Log Loss = 0.6107, ECE = 0.1495. However, it suffers from severe upward prediction skew (38/40 positive calls, 0.0% specificity, 46.67% balanced accuracy).
   - **Candidate 4 (Family E):** Verified as a rule-based cross-sectional ranker. Probability metrics are formally declared **`NOT_APPLICABLE`**.
   - **Candidate 5 (Downside Gate):** Verified as a legitimate adverse excursion probability classifier ($P(\\text{MAE} < -1.5\\%) \\in [0, 1]$). Brier Score = 0.2407, Log Loss = 0.6961, ECE = 0.1149.
   - **Filtered Strategy (C1 + C5):** Verified as a composite selection policy. Not a standalone probability forecaster; probability metrics are `NOT_APPLICABLE`.

2. **Prospective Baseline Integrity Enforced:**
   The retrospective in-sample baseline ($p=0.75$, Brier = 0.1875) is permanently classified as an in-sample descriptive figure with look-ahead bias. Prospective skill must be evaluated against the Uninformative Neutral Prior ($p=0.50$, Brier = 0.2500) and the Prospective Expanding Baseline (Brier = 0.2113).

3. **Standing Governance Invariants Preserved:**
   - `STOCK_BOT_LIVE_BROKER_ENABLED=false` strictly preserved.
   - Zero live broker orders executed.
   - Blocks 1–4 historical records remain immutable.
   - Block 5 remains frozen under SHA-256 `384862c8b31c785c00bd01b1d5626d3d56bc9fac88b343606a1faff8b1a74230` and non-settled.
   - Model promotion strictly blocked (progress: 4 of 40 settled blocks = 10.0%).

---

### SIGN-OFF

**Chief Technology Officer & Head of Quantitative Validation**  
*STOCK_BOT Automated Trading Systems Core*  
Status: **PROBABILITY_METRICS_VERIFIED_WITH_LIMITATIONS**
