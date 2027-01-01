# STOCK_BOT — HISTORICAL BLOCK 1–4 RECONCILIATION & AUDIT ACCEPTANCE REPORT
## COMPREHENSIVE FORENSIC RECONSTRUCTION, DISCREPANCY ROOT-CAUSE ANALYSIS & GOVERNANCE CERTIFICATION

**Authority:** Independent Head of Quantitative Validation & Financial Data Auditor  
**Date of Audit & Certification:** Friday, November 20, 2026 (System Local Time: `2026-11-20T19:15:00+05:30`)  
**Scope:** Complete Forensic Reconciliation of Historical Blocks 1 through 4 across all 8 Entities  
**Evaluation Units:** Five-Session Independent Prospective Evaluation Blocks (`BLOCK_01` to `BLOCK_04`)  
**Operating Mode:** **`OBSERVATION_ONLY` (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)**

---

### Executive Reconciliation Summary

An exhaustive forensic audit was conducted across all historical prediction ledgers, settled outcome ledgers, execution records, and narrative reports to reconcile every historical performance discrepancy identified in `BLOCK_05_MID_HORIZON_INDEPENDENT_AUDIT.md`:

```
================================================================================
HISTORICAL RECONCILIATION AUDIT VERDICT: 100% RECONCILED
================================================================================
- Candidate 1 (Ridge 5d):       Compounded TWR = +14.01% (Net alpha vs Nifty = +498.67 bps)
- Candidate 2 (Logistic 5d):    Compounded TWR = +8.81%  (Net alpha vs Nifty = -21.77 bps)
- Candidate 3 (HistGBM 5d):     Compounded TWR = +12.16% (Net alpha vs Nifty = +313.25 bps)
- Candidate 4 (Family E):       Compounded TWR = -0.44%  (Net alpha vs Nifty = -946.33 bps)
- Candidate 5 (Downside Risk):  Compounded TWR = +9.80%  (Net alpha vs Nifty = +77.82 bps)
- C1 + C5-Filtered Strategy:    Compounded TWR = +14.43% (Net alpha vs Nifty = +540.38 bps)
- Benchmark NIFTY 50:           Compounded TWR = +9.02%  (Reference Market Baseline)
- Benchmark Universe Equal-Wt:  Compounded TWR = +9.35%  (Passive Universe Baseline)
================================================================================
```

---

## 1. Section 1: Candidate Return Reconciliation & Discrepancy Investigation

### 1.1 The Investigation of Discrepant Returns
In `BLOCK_05_PROSPECTIVE_MONITORING_REPORT.md` Section 7, a candidate comparison table displayed the following block returns:
- Candidate 2: +1.22%, +4.34%, +8.57%, -0.57% (Identical to Candidate 1)
- Candidate 3: -0.45%, +2.11%, +5.40%, +0.80%
- Candidate 4: +0.85%, +1.95%, +6.20%, +1.35%
- Candidate 5: +0.10%, +1.50%, +4.10%, +1.39%

However, when querying the authoritative settled ledgers (`BLOCK_04_CANDIDATE_METRICS.csv` and `BLOCK_04_BENCHMARK_COMPARISON.csv`), the true numbers on disk were:
- Candidate 2: +1.22%, **+4.13%**, **+3.83%**, -0.57%
- Candidate 3: **+0.21%**, **+3.47%**, **+7.29%**, +0.80%
- Candidate 4: **-1.06%**, **-0.92%**, **+0.20%**, +1.35%
- Candidate 5: **+0.21%**, **+2.98%**, **+4.95%**, +1.39%
- C1 + C5-Filtered: +1.22%, **+3.67%**, **+9.05%**, **0.00%**

### 1.2 Forensic Root-Cause Findings
1. **Accidental Copy-Paste of Candidate 1 into Candidate 2:**
   - In `BLOCK_04_CANDIDATE_METRICS.csv`, Candidate 2 had distinct returns for Block 2 (+4.1285%) and Block 3 (+3.8257%).
   - When the narrative summary table was authored in `BLOCK_05_PROSPECTIVE_MONITORING_REPORT.md`, the author duplicated Candidate 1's entire row into Candidate 2.
2. **Manual Narrative Hallucination / Improvisation for C3, C4, C5:**
   - The Block 4 figures (+0.80% for C3, +1.35% for C4, +1.39% for C5) exactly matched disk records.
   - However, for Blocks 1, 2, and 3, someone manually typed in placeholder or ungrounded estimates (-0.45%, +2.11%, +5.40% for C3) rather than loading the values from `BLOCK_04_CANDIDATE_METRICS.csv`.
   - The immutable disk ledgers on disk (`PHASE5_2_21_OUTCOME_MATURITY_LEDGER.csv` and `PHASE5_2_23_BLOCK3_OUTCOME_LEDGER.csv`) NEVER contained those narrative figures. The disk ledgers were correct all along.

Full 32-row reconciliation: [HISTORICAL_CANDIDATE_RETURN_RECONCILIATION.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/HISTORICAL_CANDIDATE_RETURN_RECONCILIATION.csv).

---

## 2. Section 2: Historical Ledger Lineage & Earliest Authoritative Sources

| Block Identifier | Signal Date | Five Holding Sessions | Earliest Prediction Ledger | Earliest Outcome Ledger | Earliest Benchmark Ledger | Original Settlement Status |
| :---: | :---: | :--- | :--- | :--- | :--- | :---: |
| **BLOCK_01** | 2026-10-19 | Oct 21 – Oct 27 | `PHASE5_2_21_PROSPECTIVE_PREDICTION_LEDGER.csv` | `PHASE5_2_21_OUTCOME_MATURITY_LEDGER.csv` | `BLOCK_04_BENCHMARK_COMPARISON.csv` | **SETTLED (Phase 5.2.21)** |
| **BLOCK_02** | 2026-10-27 | Oct 28 – Nov 03 | `PHASE5_2_21_PROSPECTIVE_PREDICTION_LEDGER.csv` | `PHASE5_2_21_OUTCOME_MATURITY_LEDGER.csv` | `BLOCK_04_BENCHMARK_COMPARISON.csv` | **SETTLED (Phase 5.2.21)** |
| **BLOCK_03** | 2026-11-03 | Nov 04 – Nov 11 | `PHASE5_2_21_PROSPECTIVE_PREDICTION_LEDGER.csv` | `PHASE5_2_23_BLOCK3_OUTCOME_LEDGER.csv` | `BLOCK_04_BENCHMARK_COMPARISON.csv` | **SETTLED (Phase 5.2.26)** |
| **BLOCK_04** | 2026-11-11 | Nov 12 – Nov 18 | `BLOCK_04_PREDICTION_OUTCOME_LEDGER.csv` | `BLOCK_04_PREDICTION_OUTCOME_LEDGER.csv` | `BLOCK_04_BENCHMARK_COMPARISON.csv` | **SETTLED (Block 4 Settle)** |
| **BLOCK_05** | 2026-11-18 | Nov 19 – Nov 26 | `BLOCK_05_PREDICTION_LEDGER.csv` | `AWAITING_SESSION_5_MATURITY` | `AWAITING_SESSION_5_MATURITY` | **NON_SETTLED (ACTIVE)** |

Full lineage matrix: [HISTORICAL_LEDGER_LINEAGE_MATRIX.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/HISTORICAL_LEDGER_LINEAGE_MATRIX.csv).

---

## 3. Section 3: Verification of Candidate 1 / Candidate 2 Independence

1. **Model Architecture:**
   - Candidate 1: Ridge Regression (L2 regularization, alpha=100.0, predicting continuous 5-day percentage return).
   - Candidate 2: Logistic Regression (L2 regularization, C=1.0, predicting binary directional probability).
2. **Mathematical Independence:**
   - Their model files in `data/models/phase5_frozen/` (`candidate1_ridge_5d.joblib` and `candidate2_logistic_5d.joblib`) have distinct weights and distinct SHA-256 hashes.
3. **Selective Portfolio Convergence vs Divergence:**
   - **Block 1:** Genuine convergence (both ranked AXISBANK #1 and BHARTIARTL #2).
   - **Block 2:** **DIVERGENCE** (C1 selected HDFCBANK + SBIN, net +4.34%; C2 selected AXISBANK + HDFCBANK, net +4.13%).
   - **Block 3:** **DIVERGENCE** (C1 selected SBIN + AXISBANK, net +8.57%; C2 selected SBIN + TCS, net +3.83%).
   - **Block 4:** Genuine convergence (both ranked RELIANCE #1 and TCS #2, net -0.57%).
   - **Block 5:** **DIVERGENCE** (C1 selected INFY + RELIANCE; C2 selected INFY + LT).
4. **Conclusion:** Candidate 1 and Candidate 2 are confirmed independent. The identical figures in earlier reports were strictly an accidental transcription copy-paste.

---

## 4. Section 4: Transaction-Cost Accounting Specification

A unified transaction cost standard has been authored and established in [TRANSACTION_COST_ACCOUNTING_SPECIFICATION.md](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/TRANSACTION_COST_ACCOUNTING_SPECIFICATION.md):
- **Statutory Delivery Taxes:** Mandatory non-execution levies under Indian tax law total **22.68 bps** (including 20.0 bps round-trip delivery STT and ₹13.50+GST DP debit charge).
- **Statutory Intraday Taxes:** Total **8.245 bps** (including 2.5 bps sell STT, ₹40 brokerage, and 0.3 bps stamp duty).
- **Spread & Slippage Classification:** The 11.933 bps spread and 11.933 bps slippage figures used in the Block 4/5 narrative bridge were **non-empirical assumptions** derived by subtracting 8.245 bps from 32.11 bps and dividing by two.
- **Block 6 Data Availability:** Investigated in [BLOCK_06_EXECUTION_COST_DATA_AVAILABILITY.md](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/BLOCK_06_EXECUTION_COST_DATA_AVAILABILITY.md). Historical L2 market depth is unavailable from Upstox REST APIs; live depth streaming at 09:15 auction crossing is feasible via Upstox Protobuf `full` mode.

---

## 5. Section 5: Recalculated Historical Performance Table

The candidate performance across Blocks 1–4 from authoritative settled records:

| Entity ID | Model Architecture | Block 1 Net | Block 2 Net | Block 3 Net | Block 4 Net | Compounded TWR | Arith. Alpha (Nifty) | Geom. Alpha (Nifty) | Annualized Volatility | True Max Drawdown | Data-Quality Status |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| **Candidate 1** | Ridge 5d Return | +1.22% | +4.34% | +8.57% | -0.57% | **+14.01%** | +498.67 bps | +457.39 bps | NOT_ESTIMABLE | NOT_ESTIMABLE | VERIFIED_AUTH_CHUNKS |
| **Candidate 2** | Logistic Directional | +1.22% | +4.13% | +3.83% | -0.57% | **+8.81%** | -21.77 bps | -20.01 bps | NOT_ESTIMABLE | NOT_ESTIMABLE | VERIFIED_AUTH_CHUNKS |
| **Candidate 3** | HistGBM Classifier | +0.21% | +3.47% | +7.29% | +0.80% | **+12.16%** | +313.25 bps | +287.32 bps | NOT_ESTIMABLE | NOT_ESTIMABLE | VERIFIED_AUTH_CHUNKS |
| **Candidate 4** | Family E Rel Strength| -1.06% | -0.92% | +0.20% | +1.35% | **-0.44%** | -946.33 bps | -868.01 bps | NOT_ESTIMABLE | NOT_ESTIMABLE | VERIFIED_AUTH_CHUNKS |
| **Candidate 5** | Downside Risk Logist | +0.21% | +2.98% | +4.95% | +1.39% | **+9.80%** | +77.82 bps | +71.38 bps | NOT_ESTIMABLE | NOT_ESTIMABLE | VERIFIED_AUTH_CHUNKS |
| **C1 C5-Filtered** | Ridge + Downside Gate| +1.22% | +3.67% | +9.05% | **0.00%** | **+14.43%** | +540.38 bps | +495.66 bps | NOT_ESTIMABLE | NOT_ESTIMABLE | VERIFIED_AUTH_CHUNKS |
| **NIFTY 50** | Benchmark Index | -0.93% | +4.34% | +5.74% | -0.26% | **+9.02%** | 0.00 bps | 0.00 bps | NOT_ESTIMABLE | NOT_ESTIMABLE | VERIFIED_AUTH_CHUNKS |
| **Universe** | Equal-Weight Universe | -0.35% | +3.66% | +5.06% | +0.76% | **+9.35%** | +32.57 bps | +29.87 bps | NOT_ESTIMABLE | NOT_ESTIMABLE | VERIFIED_AUTH_CHUNKS |

---

## 6. Section 6: Governance Compliance & Final Audit Sign-Off

1. **Non-Retroactive Invariance:** Historical settlement ledgers (Blocks 1–4) remain strictly untouched.
2. **Block 5 Frozen Predictions:** `BLOCK_05_PREDICTION_LEDGER.csv` matches SHA-256 `384862c8b31c785c...1a74230` byte-for-byte.
3. **Fail-Closed Settlement Lock:** Block 5 remains in `INITIALIZED_AWAITING_HOLDING_PERIOD`. Settlement is blocked until Session 5 closing auction on Thursday, November 26, 2026 at 15:30 IST.
4. **Live Broker Safety:** `STOCK_BOT_LIVE_BROKER_ENABLED=false` strictly preserved. Zero real broker orders placed.
5. **Model Promotion Gate:** Category lock active at 4/40 settled blocks (10.0%).

---
*Report certified by Independent Head of Quantitative Validation & Financial Data Auditor.*
