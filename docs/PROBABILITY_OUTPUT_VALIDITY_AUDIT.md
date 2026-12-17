# PROBABILITY_OUTPUT_VALIDITY_AUDIT.md
# STOCK_BOT — PROBABILITY FORECAST VALIDITY & CALIBRATION AUDIT

**Auditor:** Independent Quantitative Research Auditor, Probability Calibration Specialist & CTO  
**Audit Scope:** Model Architecture Inspection, Output Typology Verification, and Calibration Validity across Blocks 1–4 ($N=40$ per Candidate)  
**Evaluated Artifacts:**
- `data/models/phase5_frozen/candidate1_ridge_5d.joblib` (SHA-256: `dfeb3c90...`)
- `data/models/phase5_frozen/candidate2_logistic_5d.joblib` (SHA-256: `bed57843...`)
- `data/models/phase5_frozen/candidate3_histgbm_5d.joblib` (SHA-256: `22060171...`)
- `data/models/phase5_frozen/candidate4_family_e_rel_strength.json` (SHA-256: `5a35b7d5...`)
- `data/models/phase5_frozen/candidate5_downside_risk_logistic.joblib` (SHA-256: `7c94ef47...`)

---

### 1. Executive Summary & Audit Determination

This independent audit investigates the mathematical and architectural validity of probability-based performance metrics previously attributed to Candidates 1 through 5 in `PREDICTIVE_VALIDATION_DASHBOARD.md`.

#### Key Audit Findings:
1. **Model Output Classification (Phase 1):**
   - **Candidate 1 (Ridge):** A linear regression model fitted to continuous 5-day forward return. Its raw output is $\\hat{r} \in \mathbb{R}$. In the prospective prediction ledgers, `prediction_confidence` was populated using an uncalibrated heuristic formula: $\text{confidence} = \min(50 \times |\hat{r}|, 1.0)$. This value represents a linear scaling of expected return magnitude, **not a probability of direction**. Evaluating Candidate 1 with Brier score, Log Loss, or Expected Calibration Error (ECE) is mathematically invalid and disallowed.
   - **Candidate 2 (Logistic):** A genuine binary logistic classifier fitted to $Y_{\\text{dir}} = \\mathbb{I}(r_{5d} > 0)$. Its raw output is a legitimate sigmoid probability $P(Y=1) \\in [0, 1]$ generated via `predict_proba`. Valid for probabilistic evaluation.
   - **Candidate 3 (HistGBM):** Persisted in `data/models/phase5_frozen/candidate3_histgbm_5d.joblib` as a `HistGradientBoostingClassifier`, NOT a regressor. It outputs genuine ensemble sigmoid probabilities $P(Y=1) \\in [0, 1]$. However, to enable portfolio ranking, the prediction script applied an ad-hoc affine transformation: $\\hat{r} = (P - 0.50) / 25.0$. The model exhibited extreme probability skew ($P > 0.50$ in 38 of 40 instances), yielding 0.0% specificity (never detected a down move).
   - **Candidate 4 (Family E):** A rule-based cross-sectional momentum ranking heuristic. It produces ordinal ranking scores; zero probability output exists (`prediction_confidence` hardcoded to 1.0). Probability scoring rules are `NOT_APPLICABLE`.
   - **Candidate 5 (Downside Risk):** A genuine binary logistic classifier fitted to adverse excursion $Y_{\\text{down}} = \\mathbb{I}(\\text{MAE}_{5d} < -1.5\\%)$. Its raw output is a legitimate probability $P(\\text{MAE} < -1.5\\%) \\in [0, 1]$. Valid for probabilistic evaluation.
   - **C1 + C5-Filtered Strategy:** A composite portfolio policy combining C1's return ranking with C5's risk gating. It is not an individual probability forecaster; probability metrics apply solely to its C5 constituent.

2. **Categorical Metric Separation (Phase 2):**
   Strict boundaries are established between:
   - **Continuous Error Metrics** (MSE, RMSE, MAE, $R^2$, Spearman Rank IC) $\\rightarrow$ Applicable to C1 Ridge.
   - **Probabilistic Scoring Rules** (Brier Score, Brier Skill Score, Log Loss, ECE) $\\rightarrow$ Applicable strictly to C2, C3, and C5.
   - **Directional Classification Metrics** (Accuracy, Precision, Recall, Specificity, Balanced Accuracy) $\\rightarrow$ Applicable across all models based on thresholded binary signals.

---

### 2. Phase 1 — Comprehensive Model Output Typology

| Candidate ID | Pickled Class Architecture | Raw Output Space | Prediction Ledger Field (`prediction_confidence`) | Post-Processing Transformation | Training Data Provenance | Leakage Risk | Output Classification |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Candidate 1 (Ridge)** | `sklearn.linear_model.Ridge` | $\\hat{r} \\in \\mathbb{R}$ | $\\min(50 \\times \\|\\hat{r}\\|, 1.0)$ | Continuous expected return $\\hat{r}$ thresholded at $0.0$ for direction. Confidence scaled by factor of $50$. | Pre-2019 training bars ($N=7,390$) | None | **CONTINUOUS_REGRESSOR** |
| **Candidate 2 (Logistic)** | `sklearn.linear_model.LogisticRegression` | $P(Y=1) \\in [0, 1]$ | $P(Y=1) = \\text{predict\\_proba}[:, 1]$ | $\\hat{r} = (P - 0.50) / 25.0$ applied for execution engine compatibility. | Pre-2019 training bars ($N=7,390$) | None | **DIRECTIONAL_CLASSIFIER** |
| **Candidate 3 (HistGBM)** | `sklearn.ensemble.HistGradientBoostingClassifier` | $P(Y=1) \\in [0, 1]$ | $P(Y=1) = \\text{predict\\_proba}[:, 1]$ | $\\hat{r} = (P - 0.50) / 25.0$ applied for execution engine compatibility. | Pre-2019 training bars ($N=7,390$) | None | **PROBABILISTIC_ENSEMBLE_CLASSIFIER** |
| **Candidate 4 (Family E)** | Rule-based JSON metadata | Score $\\in \\mathbb{R}$ | Fixed constant $1.0$ | Daily cross-sectional median subtraction ($r_{20d} - \\text{median}$). | Deterministic 20-day lookback | None | **CROSS_SECTIONAL_MOMENTUM_RANKING** |
| **Candidate 5 (Downside Risk)** | `sklearn.linear_model.LogisticRegression` | $P(\\text{MAE} < -1.5\\%) \\in [0, 1]$ | $P = \\text{predict\\_proba}[:, 1]$ | Direct probability gating at $P > 0.50$. | Pre-2019 training bars ($N=7,390$) | None | **ADVERSE_EXCURSION_CLASSIFIER** |
| **C1 + C5 Filtered** | Composite Pipeline (Ridge + Logistic) | Portfolio Allocation | Inherited from C1 / C5 | Position allowed if $P_{\\text{C5}} \\le 0.50$, then ranked by $\\hat{r}_{\\text{C1}}$. | Pre-2019 training bars | None | **HYBRID_SELECTION_POLICY** |

---

### 3. Phase 2 — Mathematical Validity of Probability Scoring Rules

#### Why Continuous Regressors Cannot Be Evaluated with Probability Scoring Rules:
Strictly proper scoring rules (such as Brier Score and Log Loss) require forecast inputs $p \\in [0, 1]$ that represent the predicted probability distribution over discrete binary outcomes $Y \\in \\{0, 1\\}$.
When an uncalibrated heuristic confidence $c = 50 \\times |\\hat{r}|$ is plugged into the Brier formula:
$$\\text{Brier}(c, Y) = \\frac{1}{N} \\sum_{i=1}^N (c_i - y_i)^2$$
severe mathematical fallacies occur:
1. **Sign Inversion:** For a strongly negative predicted return (e.g. $\\hat{r} = -0.010$, indicating a high conviction downward move where $y=0$), $c = 50 \\times 0.010 = 0.50$. In a binary scoring context, $0.50$ is interpreted as a 50% probability of an *upward* move, penalizing the model as uncertain when it was actually bearish.
2. **Lack of Proper Conditioning:** Scoring a magnitude score as a probability destroys proper scoring incentives, generating nonsensical Brier Skill Scores.
**Audit Ruling:** Continuous models (C1, C4) are marked **`NOT_APPLICABLE`** for all probabilistic scoring rules.

---

### 4. Phase 3 & 4 — Recalibrated Probabilistic Performance Series

Across Blocks 1–4 ($N=40$ instrument-block instances):
- **Directional Ground Truth:** 30 Actual Positives ($75.0\\%$), 10 Actual Negatives ($25.0\\%$).
- **Downside Excursion Ground Truth:** 21 Actual Downside Events ($52.5\\%$), 19 Non-Events ($47.5\\%$).

#### Summary Recalculation Table:
| Candidate | Architecture | Output Space | Directional Accuracy | Brier Score | BSS vs Neutral ($p=0.50$) | BSS vs Prospective Training Prior | Log Loss | 5-Bin ECE | Audit Verdict |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Candidate 1 (Ridge)** | Ridge Regressor | Continuous $\\hat{r}$ | 22/40 (55.0%) | **`NOT_APPLICABLE`** | **`NOT_APPLICABLE`** | **`NOT_APPLICABLE`** | **`NOT_APPLICABLE`** | **`NOT_APPLICABLE`** | Continuous regressor; evaluated via RMSE (0.0455) & Rank IC (+0.3737, $p=0.0175$). |
| **Candidate 2 (Logistic)** | Logistic Regression | $P \\in [0, 1]$ | 23/40 (57.5%) | **0.2503** | -0.0012 (-0.12%) | -0.0570 (-5.70%) | **0.6952** | **0.2657** | Valid probabilistic classifier. Underperformed neutral baseline due to high market rally prevalence. |
| **Candidate 3 (HistGBM)** | HistGBM Classifier | $P \\in [0, 1]$ | 28/40 (70.0%) | **0.2105** | +0.1580 (+15.80%) | +0.1111 (+11.11%) | **0.6107** | **0.1495** | Valid probability output, but suffers from extreme upward skew (38/40 positive calls, 0.0% specificity). |
| **Candidate 4 (Family E)** | Momentum Ranking | Score | 20/40 (50.0%) | **`NOT_APPLICABLE`** | **`NOT_APPLICABLE`** | **`NOT_APPLICABLE`** | **`NOT_APPLICABLE`** | **`NOT_APPLICABLE`** | Rule-based ranking heuristic. Disallowed from probability metrics. |
| **Candidate 5 (Downside)** | Downside Logistic | $P \\in [0, 1]$ | 27/40 (67.5%) | **0.2407** | +0.0372 (+3.72%) | +0.0524 (+5.24%) | **0.6961** | **0.1149** | Valid probability calibration for adverse excursion risk ($P(\\text{MAE} < -1.5\\%)$). Outperformed baselines. |
| **Filtered (C1 + C5)** | Composite Policy | Selection | 22/40 (55.0%) | **`NOT_APPLICABLE`** | **`NOT_APPLICABLE`** | **`NOT_APPLICABLE`** | **`NOT_APPLICABLE`** | **`NOT_APPLICABLE`** | Multi-stage decision rule. Risk gate validated through C5; return ranking through C1. |

---

### 5. Deep-Dive Audit: Candidate 3 HistGBM Classifier Pathology

#### 1. Resolution of the "Regressor vs Classifier" Ambiguity:
Forensic examination of disk artifact `data/models/phase5_frozen/candidate3_histgbm_5d.joblib` confirms that the estimator is an instance of `sklearn.ensemble.HistGradientBoostingClassifier` trained on binary directional targets `y_dir_5d = (fwd_ret_5d > 0).astype(int)`.
The persistent reference to C3 as a "Regressor" in certain earlier reports stemmed from an adapter function in the signal pipeline:
```python
# Mapping applied to convert classifier probabilities into pseudo-expected returns for ranking
predicted_return = (predict_proba[:, 1] - 0.50) / 25.0
```
This affine scaling allowed the portfolio allocator to rank C3 alongside C1 (Ridge).

#### 2. Root Cause of the 38/40 Positive Calls and 0.0% Specificity:
Across the 40 test instances in Blocks 1–4, C3's predicted probabilities ranged from **0.487 to 0.817** (mean: 0.634).
- 38 of 40 instances had $P(Y=1) > 0.50$.
- Only 2 instances had $P(Y=1) \\le 0.50$ (TCS in Block 1 at 0.487; RELIANCE in Block 4 at 0.496).
Because Blocks 2 and 3 experienced strong upward market trends (90% positive outcomes), C3's pervasive positive bias produced a deceptively high raw directional accuracy of $70.0\\%$ (28/40).
However, on the 10 instances where stocks actually declined:
- C3 predicted positive returns on **all 10 negative outcomes** (0 True Negatives, 10 False Positives).
- **Specificity = 0 / 10 = 0.0%**.
- **Balanced Accuracy = (Recall + Specificity) / 2 = (93.33% + 0.0%) / 2 = 46.67%**, which is mathematically worse than an uninformative coin toss (50.0%).
While C3's probabilities are mathematically valid in $[0, 1]$, its decision boundary is severely uncalibrated for down-market regimes.

---

### 6. Expected Calibration Error (ECE) Bin Breakdown

#### Candidate 2 (Logistic Regression, 5 Uniform Bins):
- Bin [0.0, 0.2]: 0 observations.
- Bin [0.2, 0.4]: 6 observations | Mean Prob: 0.2984 | Empirical Accuracy: 0.5000 | Gap: 0.2016
- Bin [0.4, 0.6]: 31 observations | Mean Prob: 0.5078 | Empirical Accuracy: 0.8065 | Gap: 0.2986
- Bin [0.6, 0.8]: 3 observations | Mean Prob: 0.6127 | Empirical Accuracy: 0.6667 | Gap: 0.0540
- Bin [0.8, 1.0]: 0 observations.
- **Weighted ECE = 0.2657**. (Logistic probabilities were heavily clustered around 0.50, failing to capture the 80.6% realized win rate in that bin).

#### Candidate 3 (HistGBM Classifier, 5 Uniform Bins):
- Bin [0.0, 0.2]: 0 observations.
- Bin [0.2, 0.4]: 0 observations.
- Bin [0.4, 0.6]: 14 observations | Mean Prob: 0.5496 | Empirical Accuracy: 0.9286 | Gap: 0.3789
- Bin [0.6, 0.8]: 23 observations | Mean Prob: 0.6624 | Empirical Accuracy: 0.6522 | Gap: 0.0102
- Bin [0.8, 1.0]: 3 observations | Mean Prob: 0.8136 | Empirical Accuracy: 0.6667 | Gap: 0.1469
- **Weighted ECE = 0.1495**. (Good alignment in the [0.6, 0.8] range where 23/40 predictions fell, but massive underconfidence in the [0.4, 0.6] range).

#### Candidate 5 (Downside Risk Logistic, 5 Uniform Bins):
- Bin [0.0, 0.2]: 0 observations.
- Bin [0.2, 0.4]: 1 observation | Mean Prob: 0.3609 | Empirical Accuracy: 0.0000 | Gap: 0.3609
- Bin [0.4, 0.6]: 21 observations | Mean Prob: 0.5389 | Empirical Accuracy: 0.4762 | Gap: 0.0627
- Bin [0.6, 0.8]: 11 observations | Mean Prob: 0.6905 | Empirical Accuracy: 0.4545 | Gap: 0.2360
- Bin [0.8, 1.0]: 7 observations | Mean Prob: 0.9033 | Empirical Accuracy: 0.8571 | Gap: 0.0462
- **Weighted ECE = 0.1149**. (Strongest overall calibration, particularly in high-risk bin [0.8, 1.0] where 6 of 7 adverse excursions occurred).

---

### 7. Continuous Evaluation of Candidate 1 (Ridge Regressor)

Because Candidate 1 is a continuous linear forecaster, its predictive capability was audited using established regression metrics:
- **Mean Squared Error (MSE):** $0.002073$
- **Root Mean Squared Error (RMSE):** $0.045526$ ($4.55\\%$)
- **Mean Absolute Error (MAE):** $0.035445$ ($3.54\\%$)
- **Coefficient of Determination ($R^2$):** $-0.348339$ (out-of-sample negative $R^2$, characteristic of cross-sectional asset return regressions)
- **Spearman Rank Information Coefficient (IC):** **$+0.3737$** ($p = 0.0175$)
  - The positive Rank IC is statistically significant at the $5\\%$ level ($p < 0.05$).
  - This demonstrates that while raw point forecasts had substantial variance, Candidate 1 possessed genuine cross-sectional ranking capability, correctly ordering top performers versus laggards across the universe.
  - This explains why C1 delivered positive cumulative trading returns (+14.43% net) when used for top-stock portfolio selection despite modest directional classification accuracy (55.0%).
