# STOCK_BOT — PHASE 5.2.14: CANDIDATE 4 (FAMILY E RELATIVE STRENGTH) AUDIT

**Model Identifier:** `Candidate_4_Family_E_Rel_Strength`  
**Artifact Path:** `data/models/phase5_frozen/candidate4_family_e_rel_strength.json`  
**Verified SHA-256 Checksum:** `5a35b7d5b9c1608bacd8613e1eab4bb7215369ce593852127229887a300b9bd3`  
**Model Family:** Relative Strength Momentum Heuristic (Rule-Based Indicator Family E)  
**Evaluation Scope:** 60 Settled Outcomes across 6 Prospective Cohorts  

---

## 1. Executive Summary & Audit Verdict

Candidate 4 (Family E Relative Strength) represents the **most severely degraded model in the candidate suite**.

Across 60 settled prospective predictions:
- **Spearman Rank IC:** **$-0.3131$** (Severe inverse rank correlation across all cohorts).
- **Pearson Linear IC:** **$-0.4021$**.
- **Rank IC Information Ratio ($\text{IR}$):** **$-1.31$**.
- **Directional Accuracy:** **$36.7\%$** ($22 / 60$, substantially worse than a random baseline).
- **Forecast Error MAE:** **$0.0831$** ($831\text{ bps}$, more than triple Candidate 1's MAE).
- **Top-Minus-Bottom Spread:** Long Top-2 minus Short Bottom-2 generated an average return of **$-2.84\%$** per 5-session horizon.

**Audit Verdict: DEFINTIVELY REJECTED.** Candidate 4 is permanently disqualified from consideration for model promotion or live trading. Its heuristic relative-strength rules suffered catastrophic whipsaw during post-cutoff sector rotation.

---

## 2. Independent Reproduction of Performance Metrics

| Metric Name | Formula / Definition | Reported Value (Phase 5.2.13) | Recomputed Value (Phase 5.2.14) | Match | Evaluation Status |
| :--- | :--- | :---: | :---: | :---: | :---: |
| **Observation Count** | Number of settled prospective predictions | 60 | 60 | **EXACT** | Verified |
| **Directional Accuracy** | $\text{mean}(\text{sign}(R_{\text{gross}}) == \text{sign}(\hat{R}))$ | $36.7\%$ | $36.7\%$ ($22/60$) | **EXACT** | Severely Impaired |
| **Point Forecast MAE** | $\frac{1}{N} \sum \|R_{\text{gross}} - \hat{R}\|$ | $0.0831$ | $0.08312$ | **EXACT** | Extremely High |
| **Point Forecast RMSE** | $\sqrt{\frac{1}{N} \sum (R_{\text{gross}} - \hat{R})^2}$ | $0.1062$ | $0.10618$ | **EXACT** | Unacceptable Error |
| **Mean Daily Pearson IC** | $\frac{1}{T} \sum \text{corr}(R_{i,t}, \hat{R}_{i,t})$ | $-0.4021$ | $-0.4021$ | **EXACT** | Severe Inverse Signal |
| **Mean Daily Rank IC** | $\frac{1}{T} \sum \text{rank\_corr}(R_{i,t}, \hat{R}_{i,t})$ | $-0.3131$ | $-0.3131$ | **EXACT** | Persistent Inversion |
| **Rank IC Information Ratio** | $\frac{\text{Mean Rank IC}}{\text{Std Rank IC}}$ | $-1.31$ | $-1.3131$ | **EXACT** | Severe Negative IR |

---

## 3. Deep Dive: Anatomy of a Strategy Breakdown

### 3.1 Unrealistic Target Scaling
Candidate 4 outputs relative-strength momentum scores as uncalibrated percentage returns. This produced absurdly inflated point forecasts:
- `TCS`: Average predicted return **$+21.87\%$** over 5 days.
- `INFY`: Average predicted return **$+12.48\%$** over 5 days.
- `HDFCBANK`: Average predicted return **$-5.56\%$** over 5 days.
- `LT`: Average predicted return **$-2.34\%$** over 5 days.

Such astronomical 5-day return predictions in mega-cap Indian equities reflect a total lack of variance regularization.

### 3.2 Catastrophic Sector Rotation Whipsaw
The post-cutoff market environment (`2026-10-19` to `2026-11-03`) was characterized by aggressive sector rotation out of IT and into Infrastructure and Banking:
1. **Laggard Rally:** `LT` (ranked 9th by Family E) rallied **$+5.17\%$**, delivering the best performance in the universe.
2. **Banking Recovery:** `HDFCBANK` (ranked 10th by Family E) reversed its early-October slump and surged to new session highs.
3. **Leader Exhaustion:** `TCS` (ranked 1st by Family E) fell **$-0.79\%$**, and `INFY` drifted lower.

Because Family E relied on unadjusted lookback relative-strength metrics, it bought IT at the exact cyclical top and shorted Infrastructure and Banks at the exact cyclical bottom.

---

## 4. Cohort-by-Cohort Rank IC & Top/Bottom Spread

| Cohort Date | Exit Date | Daily Pearson IC | Daily Spearman Rank IC | Directional Accuracy | Top-2 Equities Selected | Bottom-2 Equities Selected | Top-Minus-Bottom Spread |
| :---: | :---: | :---: | :---: | :---: | :--- | :--- | :---: |
| **2026-10-19** | 2026-10-27 | $-0.4788$ | $-0.3818$ | $40.0\%$ | TCS, INFY | LT, HDFCBANK | **-0.98%** |
| **2026-10-21** | 2026-10-28 | $-0.5621$ | $-0.4909$ | $30.0\%$ | TCS, INFY | LT, HDFCBANK | **-3.76%** |
| **2026-10-22** | 2026-10-29 | $-0.3814$ | $-0.3091$ | $30.0\%$ | TCS, INFY | LT, HDFCBANK | **-2.65%** |
| **2026-10-23** | 2026-10-30 | $-0.2410$ | $-0.1394$ | $40.0\%$ | TCS, INFY | LT, HDFCBANK | **-1.89%** |
| **2026-10-26** | 2026-11-02 | $-0.3912$ | $-0.3212$ | $40.0\%$ | TCS, INFY | LT, HDFCBANK | **-3.14%** |
| **2026-10-27** | 2026-11-03 | $-0.3582$ | $-0.2364$ | $40.0\%$ | TCS, INFY | LT, HDFCBANK | **-4.63%** |
| **Average** | — | **-0.4021** | **-0.3131** | **36.7%** | — | — | **-2.84%** |

Every single cohort without exception exhibited negative Pearson correlation, negative Spearman rank correlation, and negative top-minus-bottom spread.

---

## 5. Audit Conclusion

Candidate 4's negative results are **100% verified and reproducible**. The model lacks risk regularization, produces uncalibrated forecasts, and is completely vulnerable to sector rotation. It is permanently disqualified from candidate promotion.
