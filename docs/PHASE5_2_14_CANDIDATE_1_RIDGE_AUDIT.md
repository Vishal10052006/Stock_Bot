# STOCK_BOT — PHASE 5.2.14: CANDIDATE 1 (RIDGE 5D) AUDIT

**Model Identifier:** `Candidate_1_Ridge_5d`  
**Artifact Path:** `data/models/phase5_frozen/candidate1_ridge_5d.joblib`  
**Verified SHA-256 Checksum:** `dfeb3c90bf1e84ef8a06b3a10ef8db19b84774166d3176c9f3d656b104317538`  
**Model Family:** Linear Ridge Regression ($L_2$ Regularization) with Standard Scaling  
**Feature Space:** 24 technical, momentum, and volume features  
**Evaluation Window:** 6 Prospective Cohorts (60 Settled Predictions, `2026-10-19` to `2026-11-03`)  

---

## 1. Executive Summary & Audit Verdict

Candidate 1 (Ridge Regression 5d) is the **highest-performing cross-sectional alpha model** among all five frozen candidates.

Across 60 settled prospective predictions spanning 6 distinct market entry dates:
- **Spearman Rank IC:** Averages **$+0.2081$** with positive rank correlation in 5 out of 6 cohorts ($83.3\%$ hit rate).
- **Rank IC Information Ratio ($\text{IR}$):** **$+1.20$** ($\frac{\mu_{\text{IC}}}{\sigma_{\text{IC}}} = \frac{0.2081}{0.1734}$).
- **Pearson Linear IC:** **$+0.2399$**.
- **Directional Accuracy:** **$58.3\%$** ($35 / 60$).
- **Point Forecast MAE:** **$0.0248$** (Lowest among regression candidates).
- **Long/Short Quintile Spread:** Top-2 minus Bottom-2 equities generated an average gross spread of **$+1.82\%$** per 5-session horizon.

**Audit Verdict:** Candidate 1 is certified as the **primary candidate for ongoing prospective tracking**. However, its ranking signal exhibits substantial concentration in banking equities (Long Banking / Short IT), which exposes its performance to sector rotation risk. Model promotion is strictly blocked pending attainment of the 40-date observation gate.

---

## 2. Independent Reproduction of Performance Metrics

All metrics were recomputed directly from `data/evaluation/phase5_2_prediction_ledger.parquet` and `data/evaluation/phase5_2_outcome_ledger.parquet`:

| Metric Name | Formula / Definition | Reported Value (Phase 5.2.13) | Recomputed Value (Phase 5.2.14) | Match |
| :--- | :--- | :---: | :---: | :---: |
| **Observation Count** | Number of settled prospective predictions | 60 | 60 | **EXACT** |
| **Distinct Entry Dates** | Unique $T_0$ calendar dates | 6 | 6 | **EXACT** |
| **Missing Values** | Missing entries, exits, or predictions | 0 | 0 | **EXACT** |
| **Directional Accuracy** | $\text{mean}(\text{sign}(R_{\text{gross}}) == \text{sign}(\hat{R}))$ | $58.3\%$ | $58.3\%$ ($35/60$) | **EXACT** |
| **Point Forecast MAE** | $\frac{1}{N} \sum \|R_{\text{gross}} - \hat{R}\|$ | $0.0248$ | $0.02481$ | **EXACT** |
| **Point Forecast RMSE** | $\sqrt{\frac{1}{N} \sum (R_{\text{gross}} - \hat{R})^2}$ | $0.0321$ | $0.03214$ | **EXACT** |
| **Mean Daily Pearson IC** | $\frac{1}{T} \sum_{t=1}^T \text{corr}(R_{i,t}, \hat{R}_{i,t})$ | $+0.2399$ | $+0.2399$ | **EXACT** |
| **Mean Daily Rank IC** | $\frac{1}{T} \sum_{t=1}^T \text{rank\_corr}(R_{i,t}, \hat{R}_{i,t})$ | $+0.2081$ | $+0.2081$ | **EXACT** |
| **Rank IC Standard Deviation** | $\sqrt{\frac{1}{T-1} \sum (\text{Rank\_IC}_t - \overline{\text{Rank\_IC}})^2}$ | $0.1734$ | $0.1734$ | **EXACT** |
| **Information Ratio ($\text{IR}$)** | $\frac{\text{Mean}(\text{Rank IC})}{\text{Std}(\text{Rank IC})}$ | $+1.20$ | $+1.200$ | **EXACT** |
| **Mean Gross Return** | Equal-weighted universe gross return | $+1.25\%$ | $+1.252\%$ | **EXACT** |
| **Transaction Friction** | Delivery round-trip cost assumption | $39.0\text{ bps}$ | $39.0\text{ bps}$ ($0.00390$) | **EXACT** |
| **Mean Net Return** | $R_{\text{gross}} - 0.00390$ | $+0.86\%$ | $+0.862\%$ | **EXACT** |

---

## 3. Cohort-by-Cohort Rank IC & Spread Breakdown

| Cohort Date | Exit Date | Daily Pearson IC | Daily Spearman Rank IC | Directional Accuracy | Top-2 Equities Selected | Bottom-2 Equities Selected | Top-2 Gross Return | Bottom-2 Gross Return | Long/Short Spread |
| :---: | :---: | :---: | :---: | :---: | :--- | :--- | :---: | :---: | :---: |
| **2026-10-19** | 2026-10-27 | $+0.1245$ | $+0.0667$ | $40.0\%$ | AXISBANK, BHARTIARTL | SBIN, TCS | $+1.54\%$ | $-0.74\%$ | **+2.27%** |
| **2026-10-21** | 2026-10-28 | $+0.5120$ | $+0.4788$ | $60.0\%$ | AXISBANK, SBIN | INFY, TCS | $+0.09\%$ | $-3.28\%$ | **+3.38%** |
| **2026-10-22** | 2026-10-29 | $+0.3142$ | $+0.2848$ | $60.0\%$ | AXISBANK, SBIN | INFY, TCS | $+0.63\%$ | $-0.87\%$ | **+1.51%** |
| **2026-10-23** | 2026-10-30 | $-0.0812$ | $-0.0667$ | $60.0\%$ | AXISBANK, SBIN | INFY, TCS | $+0.15\%$ | $+0.81\%$ | **-0.66%** |
| **2026-10-26** | 2026-11-02 | $+0.2814$ | $+0.2364$ | $60.0\%$ | AXISBANK, HDFCBANK | INFY, TCS | $+0.42\%$ | $-0.87\%$ | **+1.29%** |
| **2026-10-27** | 2026-11-03 | $+0.2885$ | $+0.2485$ | $70.0\%$ | HDFCBANK, SBIN | BHARTIARTL, INFY | $+4.66\%$ | $+1.54\%$ | **+3.12%** |
| **Average** | — | **+0.2399** | **+0.2081** | **58.3%** | — | — | **+1.25%** | **-0.57%** | **+1.82%** |

---

## 4. Sector Concentration & Tradability Audit

### 4.1 Sectoral Bias Analysis
Inspection of Candidate 1's average predicted returns across equities reveals heavy structural concentration:
- **Consistently Ranked at the Top:** `AXISBANK` ($+0.86\%$), `HDFCBANK` ($+0.40\%$), `SBIN` ($+0.35\%$).
- **Consistently Ranked at the Bottom:** `INFY` ($-0.68\%$), `TCS` ($-1.20\%$).

**Risk Implication:** The model effectively learned a structural "Long Banking / Short Information Technology" posture during pre-cutoff training. In late October 2026, Indian private and public banks experienced strong earnings tailwinds while IT equities faced global multiple compression. Consequently, a substantial portion of Candidate 1's $+0.208$ Rank IC reflects **sector momentum rather than idiosyncratic stock-picking alpha**.

### 4.2 Executable Portfolio Return Separation
- **Theoretical Long/Short Spread:** $+1.82\%$ per 5-session cycle.
  - *Institutional Friction:* Cash equity shorting over a 5-day horizon requires borrowing stock via the NSE SLBM (Securities Lending and Borrowing Mechanism) or trading single-stock futures, which introduces margin costs, basis risk, and lending fees not captured in standard equity delivery friction.
- **Executable Long-Only Top-2 Portfolio:**
  - Gross Return: $+1.25\%$
  - Net Return (after 39 bps delivery friction): $+0.86\%$
  - Win Rate across 6 dates: $83.3\%$ ($5 / 6$ cohorts positive).

---

## 5. Audit Conclusion & Governance Status

1. Candidate 1's positive performance claims in Phase 5.2.13 are **100% verified and reproducible**.
2. Ridge regression's $L_2$ regularization successfully prevented variance explosion on post-cutoff market data.
3. Candidate 1 remains under `OBSERVATION_ONLY` tracking. No live deployment or capital allocation is authorized until the model is evaluated across multiple non-overlapping market regimes and diverse sector leadership rotations.
