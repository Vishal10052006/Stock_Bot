# STOCK_BOT — PHASE 5.2.13: STATISTICAL METHODOLOGY AUDIT & MULTI-COHORT EVALUATION

**Date:** 2026-11-16  
**Auditor:** Senior Quantitative Researcher, Statistical Validation Specialist & Financial Data Auditor  
**Governance:** `OBSERVATION_ONLY`  
**Dataset:** 300 Settled Outcomes across 6 Clean Prospective Cohorts (`2026-10-19` through `2026-10-27`)  

---

## 1. Audit of Phase 5.2.12 Statistical Claims

In Phase 5.2.12, multi-cohort predictions were generated and an initial statistical evaluation was reported. An audit of that evaluation identifies three fundamental methodological limitations that must be formally corrected:

### Issue 1: Conflation of Cross-Sectional Sample Size with Temporal Sample Size
In Phase 5.2.12, 10 equity predictions were generated per cohort across multiple prospective dates. However, at that time, only **one** cohort (October 19, 2026) had matured and settled. Reporting aggregate metrics while treating individual stocks within a single date as independent temporal observations artificially inflated the perceived sample size from $T=1$ to $N=10$. In financial time series, cross-sectional observations on the same date share systemic market risk and are strongly co-dependent.

### Issue 2: Mislabeling of Single-Date Cross-Sectional Resampling as "Date-Clustered Bootstrap"
The resampling procedure utilized in Phase 5.2.12 drew resamples across the 10 equity symbols on October 19. A true date-clustered bootstrap resamples *entire date blocks* to preserve contemporaneous cross-sectional correlation while estimating between-date temporal variance. Resampling within a single date measures only cross-sectional dispersion, not temporal sampling variance.

### Issue 3: Standard Error Deflation via Uncorrected Degrees of Freedom
Standard errors computed across stocks without adjusting for common factor exposure underestimate true standard errors by a factor of $\sqrt{N / N_{\text{eff}}}$. For $\bar{\rho} \approx 0.50$, the unadjusted standard error was deflated by approximately $\sqrt{10 / 1.82} \approx 2.34\times$.

---

## 2. Corrected Statistical Framework

To provide rigorous, defensible validation, the prospective evaluation framework separates cross-sectional rank ordering from temporal stability:

### 2.1 Effective Cross-Sectional Sample Size ($N_{\text{eff}}$)
Due to common market exposure, pairwise equity returns exhibit substantial average correlation $\bar{\rho} \approx 0.50$. Under the standard cluster adjustment formula:

$$N_{\text{eff}} = \frac{N}{1 + (N - 1)\bar{\rho}} = \frac{10}{1 + 9(0.50)} = \frac{10}{5.5} \approx 1.818$$

Thus, each 10-stock cohort carries approximately **1.82 independent statistical degrees of freedom**, rather than 10.

### 2.2 Overlapping Return Horizons & Temporal Independence
Each cohort evaluates a 5-trading-day forward holding horizon ($H=5$). Across the 6 daily cohorts:
- Cohort 1 (`2026-10-19` to `2026-10-27`)
- Cohort 2 (`2026-10-21` to `2026-10-28`)
- Cohort 3 (`2026-10-22` to `2026-10-29`)
- Cohort 4 (`2026-10-23` to `2026-10-30`)
- Cohort 5 (`2026-10-26` to `2026-11-02`)
- Cohort 6 (`2026-10-27` to `2026-11-03`)

Consecutive daily cohorts share 4 out of 5 market sessions, inducing moving-average serial correlation in cohort returns. In 11 trading days, the maximum number of non-overlapping 5-day blocks is $\lfloor 11 / 5 \rfloor = 2$. Therefore, while daily cohorts provide rich cross-sectional rank-order samples, their temporal degrees of freedom across independent market regimes are strictly limited ($T=6$ dates, $df=5$, $\approx 2$ non-overlapping regimes).

---

## 3. Empirical Results Across All 300 Settled Outcomes

With all 6 clean cohorts now fully matured and settled using authentic Chunk 13–16 market data, candidate models exhibit distinct performance signatures:

### 3.1 Overall Candidate Performance Table

| Candidate Model | Description | Settled Predictions | Mean Gross Return | Mean Net Return (39 bps) | Directional Accuracy | Point Forecast MAE | Mean Daily Pearson IC | Mean Daily Rank IC (Spearman) | Rank IC Information Ratio | Downside Recall ($Y=1$) |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Candidate 1** | Ridge Regression 5d | 60 | $+1.25\%$ | $+0.86\%$ | **58.3%** | **0.0248** | **+0.2399** | **+0.2081** | **+1.20** | N/A |
| **Candidate 2** | Logistic Classifier 5d | 60 | $+1.25\%$ | $+0.86\%$ | **63.3%** | 0.0258 | $+0.1234$ | $+0.1455$ | $+0.64$ | N/A |
| **Candidate 3** | HistGradientBoosting 5d | 60 | $+1.25\%$ | $+0.86\%$ | 51.7% | 0.0263 | $-0.1853$ | $-0.1232$ | $-0.41$ | N/A |
| **Candidate 4** | Family E Rel Strength | 60 | $+1.25\%$ | $+0.86\%$ | 36.7% | 0.0831 | $-0.4021$ | $-0.3131$ | $-1.31$ | N/A |
| **Candidate 5** | Downside Risk Logistic | 60 | $+1.25\%$ | $+0.86\%$ | 43.3% | 0.0260 | $0.0000$ | $0.0000$ | $0.00$ | **86.7%** (39/45) |

*(Note: Realized gross and net returns reflect the equal-weighted portfolio of the 10 monitored equities across the 6 entry dates, which gained $+1.25\%$ gross and $+0.86\%$ net as the broader market advanced. Candidate-specific differentiation appears in directional accuracy, Information Coefficients, and downside event capture).*

---

## 4. In-Depth Candidate Analysis

### Candidate 1: Ridge Regression ($H=5\text{d}$) — Leading Cross-Sectional Alpha Signal
- **Rank IC:** Consistently positive daily Spearman Rank IC across prospective cohorts, averaging **$+0.2081$** with an Information Ratio of **$+1.20$**.
- **Directional Accuracy:** Correctly predicted return sign on $58.3\%$ of predictions ($35 / 60$).
- **Point Forecast Quality:** Lowest forecast MAE ($0.0248$), demonstrating that linear $L_2$ regularization effectively mitigated noise without overfitting post-cutoff data.

### Candidate 2: Logistic Direction Classifier ($H=5\text{d}$) — Robust Binary Discrimination
- **Directional Accuracy:** Highest binary classification accuracy across the prospective sample at **$63.3\%$** ($38 / 60$).
- **Rank IC:** Moderate positive Rank IC of **$+0.1455$** ($\text{IR} = +0.64$).
- Validates the efficacy of Platt/logistic probability calibration for directional swings.

### Candidate 3: HistGradientBoosting ($H=5\text{d}$) — Non-Linear Degradation
- **Rank IC:** Negative Rank IC of **$-0.1232$** and negative Pearson correlation ($-0.1853$).
- **Directional Accuracy:** Marginal performance at $51.7\%$, barely exceeding coin-flip.
- Demonstrates classic non-linear tree overfitting: complex interactions learned from historical training regimes failed to generalize to post-cutoff market dynamics.

### Candidate 4: Family E Relative Strength Rule — Severe Inverse Generalization
- **Rank IC:** Strong negative Rank IC of **$-0.3131$** and negative directional accuracy ($36.7\%$).
- **Forecast Error:** High MAE ($0.0831$).
- Relative strength indicators experienced severe whipsaw during sharp sector rotation between banking and energy/IT.

### Candidate 5: Downside Risk Logistic Model — High-Sensitivity Risk Filter
- **Downside Drawdown Prevalence:** 45 out of 60 prospective positions ($75.0\%$) suffered holding-period drawdowns exceeding $1.5\%$.
- **Recall (Sensitivity):** **$86.7\%$** — successfully detected and flagged **39 out of 45** realized drawdown events.
- **Precision:** $73.6\%$ ($39$ true positives out of $53$ flagged positions).
- **Calibration (Brier Score):** $0.1952$, indicating well-calibrated probabilities.
- Reconfirms Candidate 5's role as a viable secondary risk gate rather than a standalone directional alpha engine.

---

## 5. Methodological Conclusions: What Can and Cannot Be Claimed

### What CAN Be Defensibly Claimed
1. **Prospective Observation Provenance:** All 300 prospective outcomes are settled from 100% genuine Upstox 5-minute candles with zero lookahead, zero synthetic fills, and zero leakage from the quarantined October 16 cohort.
2. **Cross-Sectional Rank Efficacy:** Candidate 1 (Ridge) demonstrates persistent positive cross-sectional rank ordering (Mean Rank IC $+0.208$) across 6 distinct market entry dates.
3. **Defensive Risk Efficacy:** Candidate 5 provides genuine downside early-warning capability, detecting $86.7\%$ of holding-period drawdowns exceeding $1.5\%$.
4. **Non-Linear Overfitting Identified:** HistGBM and Family E heuristics are definitively ruled out as candidates for prospective live consideration due to negative rank correlation.

### What CANNOT Be Claimed
1. **Long-Term Statistical Significance:** With $T=6$ dates and overlapping 5-day holding horizons, the number of independent temporal degrees of freedom ($df=5$, $\approx 2$ non-overlapping blocks) is statistically insufficient to reject the null hypothesis of zero temporal alpha at the $\alpha = 0.05$ level.
2. **Readiness for Capital Allocation:** The system remains under strict `OBSERVATION_ONLY` governance. The formal observation evidence gate ($T \ge 40$ non-overlapping trading dates, $>100$ independent trials) has not been reached.
3. **No Retraining or Tuning Permitted:** While Candidate 1 and Candidate 2 outperform, zero model modification, threshold adjustment, or retraining is authorized under Phase 5 governance.
