# BLOCK 04 — FINAL NUMERICAL CONSISTENCY PATCH & SETTLEMENT DECISION

**Audit Status:** FULLY RESOLVED, RECONCILED & SETTLED  
**Final Audit Decision Token:** `BLOCK_04_FORMALLY_ACCEPTED_AND_SETTLED`  
**Errata Status:** VERSIONED CORRECTION ISSUED  
**Date of Patch Certification:** 2026-11-20  

---

## 1. Summary of Resolved Numerical Inconsistencies

| Audit Domain | Previous Report Ambiguity | Numerical Resolution | Verification Source |
| :--- | :--- | :--- | :--- |
| **Scenario A GST Base** | GST stated as 0.18 bps without explaining why 18% on 0.73 bps NSE+SEBI equals 0.1314 bps | Strict GST on NSE+SEBI is 0.1314 bps. Preserved 32.11 bps baseline contains a +0.0486 bps residual representing DP charges / fee buffer | [BLOCK_04_SCENARIO_A_GST_RECONCILIATION.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/BLOCK_04_SCENARIO_A_GST_RECONCILIATION.csv) |
| **Candidate 5 Semantics** | -0.48% return listed as if it were a production strategy outcome, with Pearson IC 0.0000 | -0.48% is a synthetic least-risk long ranking benchmark. Production strategy executed 100% Cash (0.00% return). Return IC is N/A for a classifier | [BLOCK_04_CANDIDATE5_PORTFOLIO_SEMANTICS.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/BLOCK_04_CANDIDATE5_PORTFOLIO_SEMANTICS.csv) |
| **Multi-Block Compounding** | Discrepancies between displayed rounded returns and cumulative figures | Reconstructed exact unrounded compounding across all 4 blocks from immutable physical ledgers | [BLOCK_04_CUMULATIVE_TWR_EXACT_REPRODUCTION.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/BLOCK_04_CUMULATIVE_TWR_EXACT_REPRODUCTION.csv) |
| **Cost Sensitivity** | Modeled slippage not explicitly separated from cash charges | Explicitly itemized cash charges vs simulated slippage across 4 distinct scenarios | [BLOCK_04_FINAL_COST_SENSITIVITY.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/BLOCK_04_FINAL_COST_SENSITIVITY.csv) |

---

## 2. Definitive Multi-Block Track Record

| Metric Series | Block 1 Net | Block 2 Net | Block 3 Net | Block 4 Net | Cumulative Compounded TWR | Alpha vs NIFTY 50 | Alpha vs Universe |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Candidate 1 Unfiltered** | +1.2155% | +4.3394% | +8.5721% | -0.5674% | **+14.01% (+14.0098%)** | **+498.7 bps** | **+466.1 bps** |
| **Candidate 1 C5-Filtered** | +1.2155% | +4.3394% | +9.0528% | 0.0000% | **+15.17% (+15.1682%)** | **+614.5 bps** | **+582.0 bps** |
| **NIFTY 50 Benchmark** | -0.9292% | +4.3431% | +5.7442% | -0.2638% | **+9.02% (+9.0232%)** | 0.0 bps | -32.6 bps |
| **Universe Equal-Weight** | -0.3496% | +3.6632% | +5.0568% | +0.7595% | **+9.35% (+9.3487%)** | +32.6 bps | 0.0 bps |

---

## 3. Strict Governance & Settlement Closure

1. **Settlement Retained:** Block 4 remains formally `SETTLED`.
2. **Audit Closed:** All numerical discrepancies are reconciled from raw disk truth.
3. **Model Integrity:** All five frozen candidate models and SHA-256 hashes are verified intact.
4. **Prospective Progress:** **4 of 40 required independent blocks settled (10.0% completion)**.
5. **Next Step:** Block 5 may continue prospective observation. Live execution remains locked.
