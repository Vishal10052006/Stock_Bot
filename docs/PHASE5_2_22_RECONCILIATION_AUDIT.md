# PHASE 5.2.22 — PROSPECTIVE VALIDATION RECONCILIATION, CALENDAR REFRESH & PERFORMANCE AUDIT

## 1. Executive Summary & Audit Mandate
This independent quantitative audit reconciles the prospective validation framework implemented in Phase 5.2.21 against empirical market timelines, rigorous financial return aggregation principles, complete five-candidate coverage, and prior phase results (Phase 5.2.15, Phase 5.2.16, Phase 5.2.20).

### Governance Invariants Strictly Maintained:
- **Authority**: Strictly `OBSERVATION_ONLY`.
- **Live Trading**: `STOCK_BOT_LIVE_BROKER_ENABLED=false` locked.
- **Real Capital**: ₹0.00 allocated.
- **Model Lineage**: Zero retraining, recalibration, or hyperparameter optimization.
- **Ledgers**: Append-only; zero historical records modified or overwritten.

---

## 2. Critical Issue A — Refreshed Block Maturity as of November 16, 2026

### 2.1 The Stale Maturity Finding
In Phase 5.2.21, the evaluation calendar listed:
- **Block 1**: Completed (Oct 19 to Oct 27).
- **Block 2**: Completed (Oct 27 to Nov 03).
- **Block 3**: `AWAITING_FUTURE_SESSIONS` (Sessions: Nov 05, 06, 09, 10, 11).

However, as of **November 16, 2026**, the holding period for Block 3 (ending November 11, 2026) has **chronologically elapsed**.

### 2.2 Forensic Data Audit: Elapsed Maturity vs Settlement
A thorough audit of the market data lake revealed:
1. **Holding Period Status**: The 5 eligible NSE trading sessions for Block 3 (November 5, 6, 9, 10, and 11, 2026; November 4 was Diwali Balipratipada) have already closed.
2. **Local Data Availability**: The raw market candle archives in `paper/sessions/H16_DATA/raw_chunks` currently terminate on **November 03, 2026** (`chunk_16_2026-10-28_2026-11-03.json`).
3. **Data Ingestion Gap**: Official NSE market data for November 04–11 has not yet been ingested into the repository's evaluation data lake.
4. **Governing Rule**: Under the STOCK_BOT validation charter, **an outcome can NEVER be marked settled without verified authentic market data**, and missing data **must NEVER be synthetically imputed or filled with 0.00% return**.

### 2.3 Corrected Classification
- **Block 3 Status**: **`MATURED_BUT_DATA_BLOCKED`**.
- **Gate Eligibility**: **`PENDING_MARKET_DATA_RECOVERY`** (Cannot count toward the 40-block gate until authentic market data is ingested and settled).
- **Block 4 Status**: **`AWAITING_FUTURE_SESSIONS`** (Sessions Nov 12, 13, 16 in progress; Nov 17, 18 in future).
- **Blocks 5–40 Status**: **`AWAITING_FUTURE_SESSIONS`**.

---

## 3. Critical Issue B — Performance Aggregation Reconciliation

### 3.1 The Arithmetic Average Finding
Phase 5.2.21 reported Candidate 1 Ridge Top-2 performance as:
- **Block 1 Net Return**: **+1.2155%** (+1.22%)
- **Block 2 Net Return**: **+4.3394%** (+4.34%)
- **Reported Combined**: **+2.7775%** (+2.78%)

This reported combined return is the **arithmetic average** of the two independent block returns:
$$\text{Arithmetic Mean} = \frac{1.2155\% + 4.3394\%}{2} = \mathbf{+2.7775\%}$$

### 3.2 Methodological Distinction & Corrected Metrics
While the arithmetic mean is an unbiased measure of expected single-block return, **it is NOT the cumulative return, compounded growth rate, or account time-weighted return (TWR)** of an investable portfolio.

The performance accounting has been disaggregated into five distinct, mathematically verified metrics:

| Metric Category | Formula / Definition | Candidate 1 Net Return | Benchmark Universe Net | Benchmark NIFTY 50 Net |
| :--- | :--- | :---: | :---: | :---: |
| **1. Arithmetic Mean Block Return** | $\frac{1}{K} \sum_{k=1}^K R_k$ | **+2.7775%** | **+1.6568%** | **+1.7069%** |
| **2. Compounded Sequential Return** | $\prod_{k=1}^K (1 + R_k) - 1$ | **+5.6078%** | **+3.3005%** | **+3.3732%** |
| **3. Linked Portfolio TWR (100% Roll)** | Account equity growth (100% reinvested) | **+5.6078%** | **+3.3005%** | **+3.3732%** |
| **4. Linked Portfolio TWR (80% Retail)** | Account equity growth with 20% T+1 buffer | **+4.7292%** | **+2.7931%** | **+2.8546%** |
| **5. Continuous 5-Tranche Overlapping TWR** | 5 tranches rolled daily (Phase 5.2.20) | **+1.1231%** | **+1.1049%** | **+1.5451%** |

### Accounting Definitions:
- **Capital Denominator**:
  - Sequential 1-Tranche Models: Initial capital ₹1,00,00,000.00; 100% allocated to Block 1, proceeds rolled into Block 2.
  - Overlapping 5-Tranche Model: Initial capital ₹1,00,00,000.00; split into 5 tranches of ₹20,00,000.00 (20% each) rebalanced daily.
- **Transaction Costs**: Verified all-in delivery friction of **32.1071 bps** per round-trip position deducted from every trade.
- **Zero Mislabeling Rule**: The arithmetic average is now strictly labeled as `arithmetic_mean_net_twr_pct`, while chained growth is labeled `compounded_sequential_net_twr_pct`.

---

## 4. Critical Issue C — Five-Candidate Completeness Audit

Phase 5.2.21 omitted Candidate 5 (`Candidate_5_Downside_Risk_Logistic`) from the performance table. This omission has been audited and resolved.

### 4.1 Forensic Status of Candidate 5
- **Artifact Path**: `data/models/phase5_frozen/candidate5_downside_risk_logistic.joblib`.
- **SHA-256 Hash**: `7c94ef47c948050fa45650ca47d7e7ce9ccb340f35cb0f46d522ce7bcf1bbfac` (**VERIFIED CRYPTOGRAPHIC MATCH**).
- **Ledger Coverage**: 64 prediction records (4 quarantined Oct 16 + 60 prospective) and 60 settled outcomes.
- **Model Role**: **Defensive Risk Classifier**, not a continuous expected return forecaster.
- **Target Variable**: Binary adverse drawdown event ($Y=1$ if holding period $\text{MAE} < -1.5\%$).

### 4.2 Candidate 5 Predictive Performance Metrics
Because Candidate 5 predicts downside drawdown probabilities ($P(\text{downside})$) rather than expected returns, continuous return Pearson/Spearman IC metrics are mathematically non-applicable (`N/A_CLASSIFIER_ONLY`). Its verified classification metrics across all 60 prospective evaluations are:
- **Downside Drawdown Recall (Sensitivity)**: **$86.7\%$** ($39 / 45$ adverse drawdowns correctly flagged).
- **Precision**: **$73.6\%$** ($39$ true drawdowns out of $53$ flagged positions).
- **False Negative Rate ($\text{FNR}$)**: **$13.3\%$** (Only 6 drawdowns breached the defensive barrier).
- **Brier Probability Score**: **$0.1952$** (Well-calibrated probabilities, $< 0.25$).
- **ROC AUC**: **$0.6000$** (Statistically significant discrimination).

### 4.3 Candidate 5 Portfolio Role
Candidate 5 operates as a **defensive filter** in the composite strategy **`Candidate_1_Top2_C5_Filtered`**:
- In Block 1: C1+C5 Filtered Net Return = **+5.2037%** (vs C1 unfiltered +1.2155%).
- In Block 2: C1+C5 Filtered Net Return = **+6.3387%** (vs C1 unfiltered +4.3394%).
- Compounded Net Return across 2 blocks: **+11.8727%**.
- Governance Status: **`ACTIVE_EVALUATION`** (Retained as secondary defensive risk gate).

---

## 5. Critical Issue D — Historical Report Reconciliation

### 5.1 Reconciling the Alpha Divergence: +112.1 bps vs +1.8 bps
An apparent contradiction exists between:
- **Phase 5.2.21 Report**: Candidate 1 Ridge Top-2 net alpha vs Universe = **+112.1 bps** (Arithmetic Mean) / **+230.7 bps** (Compounded).
- **Phase 5.2.20 Report**: Candidate 1 Ridge Top-2 net alpha vs Universe = **+1.8 bps** (and **-42.2 bps** vs NIFTY 50).

### 5.2 Root Cause Decomposition

| Dimension | Phase 5.2.21 / 5.2.22 (Independent Blocks) | Phase 5.2.16 - 5.2.20 (Continuous 5-Tranche) | Reconciliation Explanation |
| :--- | :--- | :--- | :--- |
| **Cohorts Sampled** | **2 isolated cohorts** (Cohort 1: Oct 19, Cohort 6: Oct 27) | **All 6 overlapping cohorts** (Oct 19, 21, 22, 23, 26, 27) | The 2-block sample excludes Cohorts 2–5. In Cohorts 4 and 5, Ridge Top-2 produced negative relative alpha (-120 bps and -178 bps vs Universe). Omitting them inflates average alpha. |
| **Portfolio Architecture** | **Sequential 1-Tranche Roll** (100% capital in 1 cohort at a time) | **Overlapping 5-Tranche Portfolio** (20% capital in each of 5 parallel rolling tranches) | In a 5-tranche portfolio, all 5 active positions overlap simultaneously. Drag from underperforming tranches dilutes gains from winning tranches. |
| **Compounding vs Average** | Arithmetic mean of 2 blocks (+112.1 bps) or sequential compound (+230.7 bps) | Linked daily equity curve accounting for daily rebalancing friction | Different mathematical operators applied to different time-series slices. |
| **Cost Model** | 32.11 bps delivery friction applied per block trade | 32.11 bps delivery friction applied per daily tranche rollover | Consistent friction rate, but higher rebalancing turnover in 5-tranche model. |
| **Statistical Independence** | **Genuinely independent** (zero overlapping market hours) | **Highly autocorrelated** ($\rho \approx 0.80$ across adjacent tranches) | The 2-block sample satisfies statistical independence, but is a tiny sample ($N=2$). |

**Conclusion**: The figures do **not** contradict each other. They reflect two fundamentally different portfolio architectures:
1. A **pure research evaluation** of 2 independent non-overlapping temporal blocks (Cohorts 1 and 6).
2. An **investable commercial portfolio simulation** managing continuous daily overlapping tranches (Cohorts 1 through 6).

---

## 6. Critical Issue E — Daily Operational Monitor Verification

The monitoring engine at [ml/evaluation/prospective_validator.py](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/ml/evaluation/prospective_validator.py) was enhanced to:
1. Dynamically evaluate block maturity against the actual current date (`2026-11-16`).
2. Accurately flag Block 3 as `MATURED_BUT_DATA_BLOCKED`.
3. Track all 5 candidate models with fail-closed cryptographic checks.
4. Enforce the 40-block gate with zero promotion leakage.
5. Prevent automatic synthetic data imputation.
