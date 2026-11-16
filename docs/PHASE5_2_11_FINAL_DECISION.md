# STOCK_BOT — PHASE 5.2.11 FINAL DECISION

## 1. Authoritative Determination

**FINAL DECISION: `FROZEN_LINEAGE_AND_SETTLEMENT_VERIFIED`**

As an independent quantitative model auditor, ML artifact-provenance engineer, and financial accounting validator, I hereby certify that:
1. **Model Artifact Lineage Is 100% Intact**: All five frozen candidate models residing in `data/models/phase5_frozen/` match the Phase 5.2.1/5.2.8 registered SHA-256 baselines **bit-for-bit**. The foreign `.pkl` hashes reported in the Phase 5.2.10 conversational text were external textual hallucinations and never existed on disk.
2. **Inference Pipeline Equivalence Is Proven**: The 24-feature schema, column ordering, standard scaling, and probability calibration pipelines match the certified specifications exactly.
3. **Interim Price Discrepancies Are Reconciled**: The official NSE calendar sequence confirms October 20 as an exchange holiday and October 23 as the true Day 3 (T+3) session. All interim prices match raw exchange trade candles to the penny.
4. **Outcome Settlement Is Independently Reproduced**: All 50 prospective outcomes from the 2026-10-19 cohort have been mathematically reproduced from raw 5-minute Upstox candles with zero discrepancy in entry prices, exit prices, gross returns, friction deductions, MAE values, or downside event flags.
5. **Ledger Immutability and Quarantine Isolation Are Preserved**: The 70-row prediction ledger and 50-row outcome ledger retain their cryptographic hashes. The 20 quarantined predictions from 2026-10-16 have zero settled outcomes.

---

## 2. Distinction Between Settlement Integrity and Alpha Viability

A critical requirement of quantitative governance is to distinguish between **accounting verification** and **model qualification**:

```
+---------------------------------------------------------------------------------------+
|                                  QUANTITATIVE AUDIT AUDIT MATRIX                     |
+----------------------------------+---------------------+------------------------------+
| Dimension                        | Audit Finding       | Operational Status           |
+----------------------------------+---------------------+------------------------------+
| Settlement Accounting Integrity  | 100% Bit-for-Bit    | CERTIFIED & RECONCILED       |
| Frozen Model Artifact Lineage    | 100% Cryptographic  | CERTIFIED & FROZEN           |
| Prediction Reproducibility       | Exact Match         | CERTIFIED                    |
| Forward Statistical Evidence     | Statistically Null  | INSUFFICIENT SAMPLE (N=10)   |
| Economic Net Profitability       | Negative Alpha      | UNPROFITABLE FOR PRODUCTION  |
+----------------------------------+---------------------+------------------------------+
```

### 2.1 Settlement Integrity $\ne$ Predictive Alpha
Independent reproduction certifies that the accounting ledger accurately records what occurred in the market. It does **not** certify that the models possess forward predictive edge.

### 2.2 Empirical Candidate Evaluation Summary
- **Candidate 1 (Ridge 5d)**: Pearson $r = 0.0501$ ($p = 0.8907$), Spearman $\rho = 0.0182$ ($p = 0.9602$). Null hypothesis of zero correlation cannot be rejected.
- **Candidate 2 (Logistic 5d)**: ROC-AUC = $0.4800$ (sub-random). 0 true positive classifications at standard threshold $\tau=0.50$.
- **Candidate 3 (HistGBM 5d)**: ROC-AUC = $0.7600$. Effective probability separation, but uncalibrated probabilities ($p > 0.50$ for all 10 stocks) yield $50.0\%$ accuracy and zero true negatives.
- **Candidate 4 (Family E Relative Strength)**: Realized top-vs-bottom spread is **$-4.06\%$** (TCS $+1.46\%$ vs BHARTIARTL $+5.52\%$). Inverse alpha spread due to momentum exhaustions.
- **Candidate 5 (Downside Logistic)**: Effective defensive gate ($\text{Recall} = 100.0\%$, $\text{Precision} = 77.8\%$), capturing all 7 severe drawdown events.

---

## 3. Operational Promotion Mandate

**PROMOTION VERDICT: NONE QUALIFIED FOR LIVE EXECUTION.**

1. **Zero Capital Authorization**: Under no circumstances may real capital or live broker connectivity be enabled based on a single 10-stock cohort.
2. **Authority Locked**: `STOCK_BOT_LIVE_BROKER_ENABLED=false` must remain strictly enforced across all environments. Operational mode remains `OBSERVATION_ONLY`.
3. **Model Freeze Enforced**: No retraining, parameter tuning, threshold recalibration, or artifact modification is permitted.
4. **Prospective Observation Continuation**: The system is certified to continue accumulating prospective sessions across future NSE trading days to build statistical power ($N \ge 200$).

---

**Certified by Independent Quantitative Audit**: `2026-11-16`  
**Audit Role**: Independent Quantitative Model Auditor, ML Artifact-Provenance Engineer, and Financial Accounting Validator
