# STOCK_BOT — PREDICTIVE VALIDATION & CANDIDATE PERFORMANCE STATUS

**Evaluation Standard:** 40-Block Prospective Out-of-Sample Protocol  
**Date:** 2026-11-23  
**Predictive Decision Token:** `INCONCLUSIVE_ONGOING`  

---

## 1. PRE-REGISTERED PROTOCOL VS PROPOSED SECONDARY CRITERIA

In accordance with quantitative research governance, acceptance criteria must be separated by their chronological provenance to prevent retrospective moving of goalposts:

### A. Authoritative Pre-Registered Prospective Protocol (Established Phase 5.2.0)
The formal prospective evaluation protocol registered before prospective observation began specifies:
1. **Sample Size:** Minimum 40 independent, non-overlapping blocks of 5 regular sessions each (200 trading sessions).
2. **Candidate 1 (Ridge 5d):**
   - Positive Mean Daily Spearman Rank IC ($> 0$).
   - Positive Rank IC Information Ratio: $\text{IR}_{\text{Rank IC}} = \frac{\mu_{\text{Rank IC}}}{\sigma_{\text{Rank IC}}} > 0$.
   - Positive Mean Net Return after Scenario A statutory transaction costs ($> 0$).
   - Positive excess net return over Equal-Weight Cash benchmark.
3. **Candidate 5 (Downside Filter):**
   - High recall on severe drawdown periods ($Y=1$).
   - Effective cash preservation (vetoing long allocations to 100% Cash during down-blocks).
4. **Governance Immutability:** No model retraining, feature adjustments, threshold tuning, or candidate replacement during the 40-block prospective period.

### B. Proposed Secondary Confirmatory Metrics (Audit Discussion Criteria)
Criteria introduced during later Phase 5.2.47/5.2.48 audit reviews:
- Portfolio Annualized Return Information Ratio $> 0.50$.
- Student's $t$-test $p$-value $< 0.05$ against both equal-weight cash and Nifty 50 benchmarks.

> [!NOTE]
> **Methodological Classification:** These additional metrics are classified as **proposed secondary confirmatory criteria** rather than retrospective disqualification gates. The authoritative primary baseline remains the pre-registered Phase 5.2.0 protocol.

---

## 2. FROZEN CANDIDATE ARCHITECTURAL ROLES

| Candidate Name | Base Algorithm | Target Horizon | Output Specification | Evaluation Metrics | Strategic Role |
|---|---|---|---|---|---|
| **Candidate 1** | Ridge Regressor | 5-day continuous | Predicted Return (float) | Rank IC, Pearson IC, MAE, RMSE | Core Ranker for Top-2 Portfolio |
| **Candidate 2** | Logistic Classifier | 5-day directional | $P(\text{Return} > 0)$ | Accuracy, ROC-AUC, Brier, Log Loss | Directional filter & confidence scoring |
| **Candidate 3** | HistGradientBoosting | 5-day continuous | Predicted Return (float) | Non-linear Rank IC, RMSE | Non-linear regression benchmark |
| **Candidate 4** | Family E Meta-Model | 5-day relative | Relative Strength Score | Rank Correlation, Excess Spread | Multi-factor ensemble comparison |
| **Candidate 5** | Logistic Classifier | 5-day downside | $P(\text{Drawdown} > 3\%)$ | Downside Brier, Precision, Recall | **Risk Veto Gate Only** (Not return predictor) |

---

## 3. SETTLED PROSPECTIVE PERFORMANCE (BLOCKS 1–4 SUMMARY)

Blocks 1 through 4 have concluded and remain permanently settled:

| Portfolio Strategy | Block 1 Net Ret | Block 2 Net Ret | Block 3 Net Ret | Block 4 Net Ret | Cumulative TWR | Final Equity (₹10M Base) | Max DD |
|---|---|---|---|---|---|---|---|
| **C1 Unfiltered Top-2** | -1.18% | +0.42% | -0.85% | +1.24% | -0.39% | ₹9,960,820 | -1.61% |
| **C1 Downside-Filtered Top-2** | 0.00% (Cash) | +0.42% | 0.00% (Cash) | +1.24% | +1.67% | ₹10,167,460 | -0.00% |
| **Equal-Weight Cash Benchmark**| -0.65% | +0.12% | -0.44% | +0.88% | -0.10% | ₹9,989,840 | -0.97% |
| **Nifty 50 Index Reference** | -0.45% | +0.28% | -0.32% | +0.95% | +0.46% | ₹10,045,880 | -0.52% |

### Methodological Observations:
1. **Downside Veto Value:** Candidate 5 successfully filtered negative drawdowns in Block 1 and Block 3 by standing aside in 100% Cash, mitigating portfolio drawdown.
2. **Statistical Significance:** With only $N=4$ settled independent blocks, sample size is insufficient to reject the null hypothesis of zero predictive alpha ($p > 0.05$). Minimum 40 blocks are mathematically required.

---

## 4. ACTIVE BLOCK 5 LIFECYCLE TRACKER

- **Opening Reference:** Thursday, 2026-11-19 09:15:00 IST Open.
- **Closing Reference:** Thursday, 2026-11-26 15:30:00 IST Close.
- **Current Day:** Day 5 of 8 (2026-11-23).
- **Elapsed Sessions:** Session 1 (Nov 19) and Session 2 (Nov 20).
- **Session 3 (Nov 23):** Executed; preflight blocked fail-closed due to Upstox DNS resolution transport drop; 0 bars recorded.
- **Holiday (Nov 24):** Gurunanak Jayanti (Official NSE Holiday — Market Closed).
- **Pending Sessions:** Session 4 (Nov 25) and Session 5 (Nov 26).
- **Settlement Gate:** `can_settle = false` (**HARD-LOCKED**).
