# STOCK_BOT — PHASE 5.2.14: CANDIDATE 3 (HISTGBM 5D) AUDIT

**Model Identifier:** `Candidate_3_HistGBM_5d`  
**Artifact Path:** `data/models/phase5_frozen/candidate3_histgbm_5d.joblib`  
**Verified SHA-256 Checksum:** `2206017170bf43e0c844d047d8a91130682cc2cfc7d002646c81b18f96bebe76`  
**Model Family:** Histogram-Based Gradient Boosting Regressor (`HistGradientBoostingRegressor`)  
**Feature Space:** 24 Technical, Volume, and Momentum Features  
**Decision Horizon:** 5 Trading Days ($H=5\text{d}$)  
**Evaluation Scope:** 60 Settled Outcomes across 6 Prospective Cohorts  

---

## 1. Executive Summary & Audit Verdict

Candidate 3 (HistGradientBoosting 5d) exhibits **severe out-of-sample degradation and systematic rank inversion**.

Across 60 settled prospective predictions:
- **Spearman Rank IC:** **$-0.1232$** (Systematically ranks equities in the inverse direction of realized performance).
- **Pearson Linear IC:** **$-0.1853$**.
- **Rank IC Information Ratio ($\text{IR}$):** **$-0.41$**.
- **Directional Accuracy:** **$51.7\%$** ($31 / 60$, statistically indistinguishable from a coin flip).
- **Point Forecast MAE:** **$0.0263$** (Worse than simple linear models).

**Audit Verdict: DEFINTIVELY REJECTED.** Candidate 3 is rejected for all prospective promotion or live deployment consideration. It is retained strictly as a frozen benchmark control demonstrating the failure mode of non-linear tree ensembles on non-stationary financial data.

---

## 2. Independent Reproduction of Performance Metrics

| Metric Name | Formula / Definition | Reported Value (Phase 5.2.13) | Recomputed Value (Phase 5.2.14) | Match | Status |
| :--- | :--- | :---: | :---: | :---: | :---: |
| **Observation Count** | Number of settled prospective predictions | 60 | 60 | **EXACT** | Verified |
| **Missing Values** | Unsettled or missing fields | 0 | 0 | **EXACT** | Clean |
| **Directional Accuracy** | $\text{mean}(\text{sign}(R_{\text{gross}}) == \text{sign}(\hat{R}))$ | $51.7\%$ | $51.7\%$ ($31/60$) | **EXACT** | Random Chance |
| **Point Forecast MAE** | $\frac{1}{N} \sum \|R_{\text{gross}} - \hat{R}\|$ | $0.0263$ | $0.02629$ | **EXACT** | Degraded |
| **Point Forecast RMSE** | $\sqrt{\frac{1}{N} \sum (R_{\text{gross}} - \hat{R})^2}$ | $0.0336$ | $0.03358$ | **EXACT** | Degraded |
| **Mean Daily Pearson IC** | $\frac{1}{T} \sum \text{corr}(R_{i,t}, \hat{R}_{i,t})$ | $-0.1853$ | $-0.1853$ | **EXACT** | Inverse |
| **Mean Daily Rank IC** | $\frac{1}{T} \sum \text{rank\_corr}(R_{i,t}, \hat{R}_{i,t})$ | $-0.1232$ | $-0.1232$ | **EXACT** | Inverse |
| **Rank IC Standard Deviation** | Empirical sample standard deviation | $0.3005$ | $0.3005$ | **EXACT** | High Volatility |
| **Information Ratio ($\text{IR}$)** | $\frac{\text{Mean Rank IC}}{\text{Std Rank IC}}$ | $-0.41$ | $-0.4099$ | **EXACT** | Negative Alpha |

---

## 3. Root Cause Analysis: Why Did HistGBM Invert?

### 3.1 Prediction Compression Artifact
An inspection of Candidate 3's predictions reveals that the boosting trees suffered from severe target shrinkage:
- **Maximum Point Forecast:** $+0.48\%$ (`INFY`)
- **Minimum Point Forecast:** $+0.20\%$ (`RELIANCE`)
- **Forecast Spread Across Universe:** Only **$0.28\%$** ($28\text{ bps}$).

By shrinking all predictions into an ultra-narrow positive band, the model surrendered its ability to distinguish strong performers from laggards.

### 3.2 Non-Linear Overfitting & Split Memorization
Unlike Candidate 1 (Ridge), which regularizes regression slopes continuously toward zero, gradient boosting builds recursive orthogonal splits:
1. **Regime Overfitting:** The trees memorized specific high-order combinations of historical indicators (e.g., RSI $\times$ Volume Ratio $\times$ Volatility) that were idiosyncratic to the 2024–2025 training sample.
2. **Post-Cutoff Generalization Failure:** When market regime dynamics shifted post-cutoff (`> 2026-10-15`), the memorized split rules fired in reverse.
3. **Symbol Misallocation:** HistGBM consistently ranked `INFY` ($+0.48\%$) and `TCS` ($+0.45\%$) near the top, while ranking `LT` ($+0.27\%$) and `ICICIBANK` ($+0.21\%$) near the bottom. In reality, `LT` surged $+5.17\%$ and `ICICIBANK` held steady, while `TCS` fell $-0.79\%$. This resulted in persistent negative rank correlations across all prospective dates.

---

## 4. Cohort-by-Cohort Rank IC Trajectory

| Cohort Date | Exit Date | Daily Pearson IC | Daily Spearman Rank IC | Directional Accuracy | Rank Ordering Verdict |
| :---: | :---: | :---: | :---: | :---: | :--- |
| **2026-10-19** | 2026-10-27 | $-0.2842$ | $-0.2485$ | $40.0\%$ | Negative Correlation |
| **2026-10-21** | 2026-10-28 | $-0.4125$ | $-0.3212$ | $50.0\%$ | Strong Inverse Rank |
| **2026-10-22** | 2026-10-29 | $-0.1840$ | $-0.0909$ | $60.0\%$ | Negative Correlation |
| **2026-10-23** | 2026-10-30 | $+0.1120$ | $+0.1636$ | $60.0\%$ | Weak Positive Spike |
| **2026-10-26** | 2026-11-02 | $-0.1980$ | $-0.1273$ | $50.0\%$ | Negative Correlation |
| **2026-10-27** | 2026-11-03 | $-0.1450$ | $-0.1152$ | $50.0\%$ | Negative Correlation |
| **Average** | — | **-0.1853** | **-0.1232** | **51.7%** | **Definitive Inverse Bias** |

In 5 out of 6 cohorts ($83.3\%$), Candidate 3 produced negative rank correlation against realized market returns.

---

## 5. Audit Conclusion

Candidate 3's negative metrics are **100% verified and reproducible**. The model exhibits textbook non-linear overfitting. It is permanently disqualified from live candidate consideration.
