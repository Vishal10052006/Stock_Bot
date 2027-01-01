# STOCK_BOT — P0 FINAL REMAINING DISCREPANCIES RESOLUTION
## PORTFOLIO SELECTIONS, ROW COUNTS, DP TARIFFS & CLOSURE RESOLUTION

**Authority:** Senior Quantitative Auditor and Trading-System Financial Controls Engineer  
**Audit Date:** Saturday, November 21, 2026 (System Local Time: `2026-11-21T07:48:00+05:30`)  
**Scope:** Resolution of Remaining Portfolio Selection Lineage, Row Count, and DP Tariff Discrepancies  

---

### 1. Resolution of Selection Lineage Discrepancy (Blocks 2 & 3)

| Block | Candidate | Previously Reported Narrative Selection | Ground Truth Frozen Prediction Ledger Selection | Source of Narrative Erratum | Ground Truth Verification Ledger |
| :---: | :---: | :--- | :--- | :--- | :--- |
| **BLOCK_02** | **Candidate 1** | HDFCBANK + ICICIBANK | **HDFCBANK + SBIN** | Author of narrative text misread C1 Rank 2 SBIN as ICICIBANK. | `docs/PHASE5_2_21_PROSPECTIVE_PREDICTION_LEDGER.csv` |
| **BLOCK_02** | **Candidate 2** | HDFCBANK + RELIANCE | **AXISBANK + HDFCBANK** | Author of narrative text misread C2 Rank 1 AXISBANK as RELIANCE. | `docs/PHASE5_2_21_PROSPECTIVE_PREDICTION_LEDGER.csv` |
| **BLOCK_03** | **Candidate 1** | INFY + RELIANCE | **SBIN + AXISBANK** | Author accidentally pasted Block 5 prospective selections into Block 3 text. | `docs/PHASE5_2_23_BLOCK3_OUTCOME_LEDGER.csv` |
| **BLOCK_03** | **Candidate 2** | AXISBANK + TCS | **SBIN + TCS** | Author of narrative text misread C2 Rank 1 SBIN as AXISBANK. | `docs/PHASE5_2_23_BLOCK3_OUTCOME_LEDGER.csv` |

**Audit Verdict:** Disk-persisted prediction and outcome ledgers are 100% authoritative, immutable, and consistent. The earlier discrepancies existed purely as narrative prose drafting errors.

---

### 2. Resolution of Entity & Row Count Discrepancy (32 vs 36 Rows)

- **The Issue:** The earlier report stated "32 rows from 8 entities $\times$ 4 blocks", but displayed 9 entities in its summary table: C1, C2, C3, C4, C5, Filtered Strategy A, Filtered Strategy B, NIFTY 50, and Universe EW.
- **The Resolution:**
  - `Filtered Strategy A` and `Filtered Strategy B` are **not separate model systems**; they represent **two alternative calculation definitions** of the same underlying defensive cash strategy:
    * **Definition A (Benchmark Table):** Block 2 return is +3.6670% (4-block compounded TWR = +14.43%).
    * **Definition B (Exact Reproduction):** Block 2 return is +4.3394% (4-block compounded TWR = +15.17%).
  - If counting canonical entities with one primary strategy definition (Def A): **8 entities $\times$ 4 blocks = 32 rows**.
  - If counting all displayed rows including both calculation variants (Def A and Def B): **9 entities $\times$ 4 blocks = 36 rows**.
  - Both registers have been reconciled with zero duplicates and zero missing values in `P0_ENTITY_AND_ROW_COUNT_AUDIT.csv`.

---

### 3. Resolution of DP Cost Allocation (1 Scrip vs 2 Scrips)

- **The Issue:** The previous report calculated a statutory delivery floor of 23.8175 bps based on 1 scrip DP charge ($₹15.93$). The evaluated strategy holds 2 stocks.
- **The Resolution:**
  - For a 2-stock portfolio ($₹50,000$ per stock), 2 demat debits occur upon sale, totaling $2 \times ₹15.93 = ₹31.86$ ($3.1860\text{ bps}$).
  - True statutory delivery floor for 2 scrips is **25.4105 bps**.
  - The historical fixed deduction of 32.11 bps preserves an execution friction buffer of **+6.6995 bps**.
  - Preserved historical ledgers remain unaltered to protect accounting contracts.
