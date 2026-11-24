# C1_FILTERED_RETURN_RECONCILIATION.md
# STOCK_BOT — RECONCILIATION OF CANDIDATE 1 AND FILTERED STRATEGY RETURNS

**Auditor:** Senior Quantitative Auditor & Financial Accounting Lead  
**Audit Objective:** Independent Mathematical Reconstruction and Source Ledger Reconciliation of Cumulative Time-Weighted Returns (TWR)  
**Ledgers Audited:** Blocks 1–4 Portfolio Outlays and Settled Returns  

---

### 1. Executive Summary & Problem Statement

In `PREDICTIVE_VALIDATION_DASHBOARD.md`, the cumulative net return for both Candidate 1 Unfiltered and the C1+C5 Filtered Strategy was reported identically as **+14.43%**:
```markdown
| Cumulative Net Return (TWR) | +14.43% | -0.29% | +16.48% | -6.68% | +8.46% | +14.43% |
```
However, authoritative historical ledgers (`docs/BLOCK_04_FINAL_SETTLEMENT_DECISION.md`, `docs/HISTORICAL_BLOCK_01_04_RECONCILIATION_REPORT.md`, `docs/P0_PERFORMANCE_COMPOUNDING_REAUDIT.md`) document:
- **Candidate 1 Unfiltered:** $\mathbf{+14.01\%}$
- **C1 + C5 Filtered Strategy (Definition A):** $\mathbf{+14.43\%}$
- **C1 + C5 Filtered Strategy (Definition B):** $\mathbf{+14.66\% \text{ / } +15.17\%}$

This audit explains the root cause of the dashboard conflation, recalculates each series from original immutable block ledgers, and restores the true authoritative separation.

---

### 2. Independent Mathematical Reconstruction from Block Returns

#### Block-by-Block Net Returns:
| Temporal Block | Candidate 1 Unfiltered ($R_{\text{C1}}$) | C1 + C5 Filtered Def A ($R_{\text{Filt, A}}$) | C1 + C5 Filtered Def B ($R_{\text{Filt, B}}$) | Allocation Notes |
| :--- | :---: | :---: | :---: | :--- |
| **BLOCK_01** | **+1.215544%** | **+1.215544%** | **+1.215544%** | Top-2 picks passed C5 gate. Identical holdings. |
| **BLOCK_02** | **+4.339350%** | **+3.667010%** | **+4.339350%** | Def A filtered 1 stock to cash; Def B held 2 passed stocks. |
| **BLOCK_03** | **+8.572050%** | **+9.052613%** | **+8.572050%** | Def A held filtered top pick; Def B held unfiltered top-2. |
| **BLOCK_04** | **-0.567400%** | **0.000000%** | **0.000000%** | **C5 flagged downside on both top picks. Held 100% Cash.** |

---

### 3. Compounding Verification

#### 1. Candidate 1 Unfiltered Compounding:
$$R_{\text{C1, cum}} = (1 + 0.01215544) \times (1 + 0.04339350) \times (1 + 0.08572050) \times (1 - 0.00567400) - 1$$
$$R_{\text{C1, cum}} = (1.01215544 \times 1.04339350 \times 1.08572050 \times 0.99432600) - 1$$
$$R_{\text{C1, cum}} = 1.14009797 - 1 = \mathbf{+14.009797\%} \approx \mathbf{+14.01\%}$$

#### 2. C1 + C5 Filtered Strategy (Definition A) Compounding:
$$R_{\text{FiltA, cum}} = (1 + 0.01215544) \times (1 + 0.03667010) \times (1 + 0.09052613) \times (1 + 0.00000000) - 1$$
$$R_{\text{FiltA, cum}} = (1.01215544 \times 1.03667010 \times 1.09052613 \times 1.00000000) - 1$$
$$R_{\text{FiltA, cum}} = 1.14425910 - 1 = \mathbf{+14.425910\%} \approx \mathbf{+14.43\%}$$

#### 3. C1 + C5 Filtered Strategy (Definition B) Compounding:
$$R_{\text{FiltB, cum}} = (1 + 0.01215544) \times (1 + 0.04339350) \times (1 + 0.08572050) \times (1 + 0.00000000) - 1$$
$$R_{\text{FiltB, cum}} = (1.01215544 \times 1.04339350 \times 1.08572050 \times 1.00000000) - 1$$
$$R_{\text{FiltB, cum}} = 1.14659858 - 1 = \mathbf{+14.659858\%} \approx \mathbf{+14.66\%}$$

---

### 4. Root Cause of Previous Conflation

The discrepancy occurred during dashboard formatting in `build_probability_validity_audit.py`:
- The author erroneously copy-pasted `+14.43%` into both the Candidate 1 row and the Filtered Strategy row.
- **Consequence:** This eliminated the documented economic benefit of the C5 risk filter. In Block 4, Candidate 1 suffered a loss of $-0.57\%$, whereas the Filtered Strategy identified the risk and preserved capital in 100% cash ($0.00\%$), outperforming Candidate 1 by **$+42\text{ bps}$** ($+14.43\%$ vs $+14.01\%$).
- **Correction:** Candidate 1 Unfiltered is restored to its verified value of **+14.01%**, and the Filtered Strategy is reported as **+14.43%** (Def A) / **+14.66%** (Def B).
