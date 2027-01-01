# FINAL_PROBABILITY_AUDIT_DECISION.md
# STOCK_BOT — FINAL CTO AUDIT DECISION: DISCREPANCY RESOLUTION & CERTIFICATION

**Date:** 2026-11-21T09:40:00+05:30  
**Authority:** Chief Technology Officer, Senior Quantitative Auditor & Financial Controls Lead  
**Audit Evaluation:** Final Discrepancy Reconciliation Across Blocks 1–4 ($N=40$ per Candidate)  

---

### EXECUTIVE DETERMINATION

**DECISION:** `FINAL_METRICS_RECONCILED_WITH_LIMITATIONS`

#### Summary of Formal Resolutions:
1. **Directional Confusion Matrices Reconciled (Section 1):**
   - Matrix 1 ($\text{C1: } 17, 5, 13, 5$ and $\text{C2: } 17, 4, 13, 6$) is certified as the sole authoritative source-backed truth on disk.
   - Matrix 2 ($\text{C1: } 19, 7, 11, 3$ and $\text{C2: } 20, 7, 10, 3$) is permanently expunged as an unsourced manual drafting error.
2. **Brier Skill Score Arithmetic Reconciled (Section 2):**
   - The apparent contradiction ($1 - 0.2407 / 0.2368 = +5.24\%$) was caused by conflating the directional baseline ($0.2368$) with the adverse-excursion downside baseline ($0.2540$).
   - Candidate 5's skill scores are mathematically certified against true downside baselines:
     - Neutral ($p=0.50$, Brier $= 0.2500$): $\text{BSS} = \mathbf{+3.72\%}$
     - Static Training ($p=0.5930$, Brier $= 0.2540$): $\text{BSS} = \mathbf{+5.24\%}$
     - Sequential Expanding (Brier $= 0.2804$): $\text{BSS} = \mathbf{+14.17\%}$
3. **Candidate 1 Rank IC Dependence Disclosed (Section 3):**
   - Pooled Rank IC of $+0.3737$ ($p=0.0175$) is recognized as an unclustered descriptive statistic with pseudoreplication.
   - Cluster-aware block testing yields mean $\text{IC} = +0.1212$ with $t(3) = 1.3682$ and $p = 0.2647$.
   - Formally designated as **`INSUFFICIENT_INDEPENDENT_BLOCKS`**. Predictive edge cannot legitimately be claimed until 40 settled blocks are achieved.
4. **Historical Returns Conflation Resolved (Section 4):**
   - Candidate 1 Unfiltered compounded TWR is restored to **+14.01%** (Block 4 net return: $-0.57\%$).
   - C1 + C5 Filtered Strategy compounded TWR is verified at **+14.43%** (Def A) / **+14.66%** (Def B), correctly capturing the $+42\text{ bps}$ preservation benefit of holding 100% cash in Block 4.
5. **C5 Small-Sample Calibration Uncertainty Disclosed (Section 5):**
   - In Bin [0.8, 1.0], 6 of 7 events were realized ($85.71\%$), but the exact 95% Clopper-Pearson CI is $[0.4213, 0.9964]$.
   - The empirical ECE of $0.1149$ is certified with an explicit small-sample disclosure; claims of "strong calibration" without uncertainty bounds are prohibited.

---

### STANDING GOVERNANCE INVARIANTS

- `STOCK_BOT_LIVE_BROKER_ENABLED=false` strictly preserved.
- Zero live broker orders executed.
- Blocks 1–4 settled ledgers remain immutable.
- Block 5 remains frozen under SHA-256 `384862c8b31c785c00bd01b1d5626d3d56bc9fac88b343606a1faff8b1a74230` and non-settled.
- Model promotion strictly blocked (progress: 4 of 40 settled blocks = 10.0%).

---

### SIGN-OFF

**Chief Technology Officer & Head of Quantitative Validation**  
*STOCK_BOT Automated Trading Systems Core*  
Status: **FINAL_METRICS_RECONCILED_WITH_LIMITATIONS**
