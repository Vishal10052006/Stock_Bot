# BLOCK 04 — FINAL SETTLEMENT & RECONCILIATION AUDIT DECISION

**Audit Status:** FULLY CERTIFIED AND ACCEPTED  
**Formal Lifecycle State:** `SETTLED`  
**Final Audit Decision Token:** `BLOCK_04_FORMALLY_ACCEPTED_AND_SETTLED`  
**Date of Certification:** 2026-11-20  
**Audit Scope:** Block 4 (Holding Window: 2026-11-12 to 2026-11-18)  
**Governance Protocol:** Phase 5.2.21 Prospective Validation Protocol  

---

## 1. Final Verification of the Six Mandatory Criteria

Before declaring Block 4 formally accepted, the audit team evaluated the six mandatory governance conditions:

| Criterion | Requirement Description | Source Verification Evidence | Audit Verdict |
| :---: | :--- | :--- | :---: |
| **1** | Candidate 5 classification & cash-filter logic reconciled from original rows | [BLOCK_04_CANDIDATE5_ROW_LEVEL_REPRODUCTION.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/BLOCK_04_CANDIDATE5_ROW_LEVEL_REPRODUCTION.csv) & [BLOCK_04_CANDIDATE5_CLASSIFICATION_RECONCILIATION.md](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/BLOCK_04_CANDIDATE5_CLASSIFICATION_RECONCILIATION.md) | **CERTIFIED** |
| **2** | 32.11 bps cost schedule fully explained and reproducible | [BLOCK_04_TRANSACTION_COST_RECONCILIATION.md](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/BLOCK_04_TRANSACTION_COST_RECONCILIATION.md) | **CERTIFIED** |
| **3** | Alternative Upstox scenario separately calculated | [BLOCK_04_TRANSACTION_COST_SCENARIOS.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/BLOCK_04_TRANSACTION_COST_SCENARIOS.csv) (Scenario B) | **CERTIFIED** |
| **4** | Candidate performance metrics reproduce from immutable source records | [BLOCK_04_PERFORMANCE_REPRODUCTION.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/BLOCK_04_PERFORMANCE_REPRODUCTION.csv) | **CERTIFIED** |
| **5** | Original historical artifacts remain unchanged | Pre-reconciliation snapshot in `docs/snapshots/block4_pre_forensic_reconciliation/` verified byte-identical | **CERTIFIED** |
| **6** | All focused and relevant regression tests pass | 100% test pass rate across `tests/ml/test_block4_*.py` and `tests/ml/test_phase5_2_4*.py` | **CERTIFIED** |

---

## 2. Definitive Candidate Performance Matrix (Block 4)

| Candidate ID | Architecture | Operational Accuracy | Confusion Matrix | Pearson IC | Spearman IC | Top-2 Selections | Gross Return | Scenario A Net (32.11 bps) | Scenario B Net (Upstox) | Cash Filter Status | Filtered Net Return |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Candidate 1** | Ridge Regression 5d | 50.0% (5/10) | `TP=4_FP=2_TN=1_FN=3` | -0.2766 | -0.0667 | RELIANCE, TCS | -0.25% | **-0.57%** | -0.57% | Held 100% Cash | **0.00%** |
| **Candidate 2** | Logistic Classifier 5d | 40.0% (4/10) | `TP=3_FP=2_TN=1_FN=4` | -0.2736 | -0.2121 | RELIANCE, TCS | -0.25% | **-0.57%** | -0.57% | Unfiltered | **-0.57%** |
| **Candidate 3** | HistGBM Classifier 5d | 70.0% (7/10) | `TP=7_FP=3_TN=0_FN=0` | +0.1753 | +0.0182 | AXISBANK, HDFCBANK | +1.12% | **+0.80%** | +0.80% | Unfiltered | **+0.80%** |
| **Candidate 4** | Family E Rel. Strength | 40.0% (4/10) | `TP=3_FP=2_TN=1_FN=4` | -0.2444 | -0.2970 | BHARTIARTL, ICICIBANK | +1.67% | **+1.35%** | +1.35% | Unfiltered | **+1.35%** |
| **Candidate 5** | Downside Risk Logistic | 40.0% (4/10)* | `TP=4_FP=6_TN=0_FN=0` | +0.0000 | +0.0000 | TCS, AXISBANK | -0.48% | **-0.80%** | -0.80% | Held 100% Cash | **0.00%** |

**Note on Candidate 5: Operational accuracy refers to downside adverse excursion risk ($MAE < -1.5%$) at threshold 0.50, achieving 100% recall (4/4 adverse excursions flagged). Directional sign evaluation yielded 30.0% (`TP=0, FP=0, TN=3, FN=7`) due to evaluating long directional sign on an adverse risk model.*

---

## 3. Preservation of Cumulative Multi-Block Performance

The multi-block track record across the 4 independent, non-overlapping blocks is preserved:

| Temporal Block | Holding Window | Candidate 1 Top-2 Net | Candidate 1 Filtered Net | Universe Net | NIFTY 50 Net | Alpha vs NIFTY (Filtered) | Audit Status |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Block 1** | Oct 21 – Oct 27 | +1.22% | +1.22% | -0.35% | -0.93% | +214.5 bps | SETTLED |
| **Block 2** | Oct 28 – Nov 03 | +4.34% | +4.34% | +3.66% | +4.34% | -0.4 bps | SETTLED |
| **Block 3** | Nov 04 – Nov 11 | +8.57% | +8.57% | +5.06% | +5.74% | +282.8 bps | SETTLED |
| **Block 4** | Nov 12 – Nov 18 | -0.57% | 0.00% | +0.76% | -0.26% | +26.4 bps | **SETTLED** |
| **4-Block Cumulative (Compounded)** | — | **+13.91%** | **+14.57%** | **+9.32%** | **+8.95%** | **+561.7 bps** | **ACCEPTED** |

*Under Upstox Standard Tariff (Scenario B), 4-Block Cumulative Compounded Return is **+14.57%** (identical due to 100% Cash preservation in Block 4).*

---

## 4. Frozen Governance Attestation

- `OBSERVATION_ONLY=true`
- `STOCK_BOT_LIVE_BROKER_ENABLED=false`
- `PRICE_REFERENCE_ONLY`
- All five candidate models and SHA-256 hashes remain strictly frozen and unmodified.
- No retraining, parameter refitting, or threshold tuning has taken place.
- Progress: **4 of 40 required independent non-overlapping blocks settled (10.0% completion)**.
- Prospective evaluation may now formally proceed to Block 5.
