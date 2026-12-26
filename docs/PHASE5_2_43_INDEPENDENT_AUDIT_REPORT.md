# PHASE 5.2.43 INDEPENDENT AUDIT REPORT: FINAL ORDER-TO-PORTFOLIO LEDGER CONSISTENCY

**Phase:** STOCK_BOT — Phase 5.2.43  
**Audit Date:** 2026-11-18T18:46:00+05:30  
**Lead Auditor:** Senior Quantitative Auditor, Indian Securities Compliance Specialist & Portfolio Accounting Engineer  
**Governance State:** OBSERVATION_ONLY | Broker Offline (`STOCK_BOT_LIVE_BROKER_ENABLED=false`) | 5 Frozen Model Hashes Intact  
**Evaluation Status:** Block 4 `IN_PROGRESS` (Active Session 5 on 2026-11-18; fail-closed premature settlement prevented)  
**Deliverables Produced:**
- [PHASE5_2_43_ORDER_CONSISTENCY_LEDGER.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_43_ORDER_CONSISTENCY_LEDGER.csv)
- [PHASE5_2_43_TRANCHE_CONSISTENCY_LEDGER.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_43_TRANCHE_CONSISTENCY_LEDGER.csv)
- [PHASE5_2_43_PORTFOLIO_CONSISTENCY_LEDGER.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_43_PORTFOLIO_CONSISTENCY_LEDGER.csv)
- [PHASE5_2_43_DISCREPANCY_RECONCILIATION_REGISTER.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_43_DISCREPANCY_RECONCILIATION_REGISTER.csv)
- [PHASE5_2_43_SOURCE_HASH_REGISTER.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_43_SOURCE_HASH_REGISTER.csv)
- [PHASE5_2_43_TEST_REPORT.md](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_43_TEST_REPORT.md)
- [PHASE5_2_43_FINAL_DECISION.md](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_43_FINAL_DECISION.md)

---

## 1. Executive Summary & Audit Mandate

Phase 5.2.43 establishes final, decimal-exact consistency across every individual order, tranche, and consolidated portfolio ledger in the integer-share simulation. It eliminates all residual 1-paise variance between displayed component arithmetic and reported net values, reports both unrounded and commercial half-up rounded accounting paths, and certifies that the core accounting identities hold without balancing entries or offsetting errors:

$$\text{Gross Realized P\&L} - \text{Total Cash Charges} - \text{Applicable Slippage} \equiv \text{Net Realized P\&L}$$
$$\text{Allocated Capital} + \text{Net Realized P\&L} \equiv \text{Closing Simulated Cash}$$
$$\sum \text{Order Nets} \equiv \text{Tranche Net} \quad \text{and} \quad \sum \text{Tranche Nets} \equiv \text{Portfolio Net}$$

---

## 2. Forensic Reconciliation of Scenario A Orders

In Phase 5.2.42, net P&L was taken from unrounded calculations and separately quantized, which caused displayed row subtractions to show a ₹0.01 delta against rounded component subtraction.

### Forensic Investigation:

1. **Order T3 SBIN:**
   - Unrounded Gross: ₹3,389.750000 ($\rightarrow$ ₹3,389.75)
   - Unrounded Charges: ₹2,243.857636 ($\rightarrow$ ₹2,243.86)
   - Unrounded Slippage A: ₹969.825206 ($\rightarrow$ ₹969.83)
   - Unrounded Net: $3389.75 - 2243.857636 - 969.825206 = \mathbf{176.067158}$
   - Component Subtraction: $3389.75 - 2243.86 - 969.83 = \mathbf{₹176.06}$
   - **Root Cause:** Both charges and slippage rounded UP ($+0.002364$ and $+0.004794$, total $+0.007158$), causing the displayed component deduction to be ₹0.01 greater than true continuous unrounded deductions.
   - **Authoritative Ledger Resolution:** Authoritative cash ledger records **₹176.06**. The row identity $3389.75 - 2243.86 - 969.83 = \mathbf{₹176.06}$ holds with ₹0.00 residual error.

2. **Order T4 AXISBANK:**
   - Unrounded Gross: −₹9,009.000000 ($\rightarrow$ −₹9,009.00)
   - Unrounded Charges: ₹2,229.571664 ($\rightarrow$ ₹2,229.57)
   - Unrounded Slippage A: ₹969.204600 ($\rightarrow$ ₹969.20)
   - Unrounded Net: $-9009.00 - 2229.571664 - 969.204600 = \mathbf{-12207.776264}$
   - Component Subtraction: $-9009.00 - 2229.57 - 969.20 = \mathbf{-₹12,207.77}$
   - **Root Cause:** Both charges and slippage rounded DOWN in absolute magnitude, so direct subtraction of displayed figures yielded −₹12,207.77 instead of the rounded unrounded net −₹12,207.78.
   - **Authoritative Ledger Resolution:** Authoritative cash ledger records **-₹12,207.77**. The row identity $-9009.00 - 2229.57 - 969.20 = \mathbf{-₹12,207.77}$ holds with ₹0.00 residual error.

---

## 3. Forensic Reconciliation of Scenario B Records

In Phase 5.2.42, three Scenario B orders recorded unrounded-then-rounded nets rather than component-derived nets, which introduced a ₹0.01 delta between the sum of order nets and tranche component subtractions:

1. **Tranche 1 (T1 SBIN):**
   - Unrounded Net: $-9635.247310 \rightarrow -₹9,635.25$.
   - Component Subtraction: $-6435.60 - 2233.16 - 966.48 = \mathbf{-₹9,635.24}$.
   - Authoritative order net is set to **-₹9,635.24**.
   - Order net sum: $+5038.41 - 9635.24 = \mathbf{-₹4,596.83}$.
   - Tranche component net: $1824.40 - 4481.27 - 1939.96 = \mathbf{-₹4,596.83}$.
   - **Delta: ₹0.00.**

2. **Tranche 3 (T3 AXISBANK):**
   - Unrounded Net: $-3619.235296 \rightarrow -₹3,619.24$.
   - Component Subtraction: $-410.50 - 2239.35 - 969.38 = \mathbf{-₹3,619.23}$.
   - Authoritative order net is set to **-₹3,619.23**.
   - Order net sum: $-3619.23 + 174.42 = \mathbf{-₹3,444.81}$.
   - Tranche component net: $2979.25 - 4483.21 - 1940.85 = \mathbf{-₹3,444.81}$.
   - **Delta: ₹0.00.**

3. **Tranche 4 (T4 HDFCBANK):**
   - Unrounded Net: $+14127.015286 \rightarrow +₹14,127.02$.
   - Component Subtraction: $17363.35 - 2258.17 - 978.17 = \mathbf{+₹14,127.01}$.
   - Authoritative order net is set to **+₹14,127.01**.
   - Order net sum: $-12203.41 + 14127.01 = \mathbf{+₹1,923.60}$.
   - Tranche component net: $8354.35 - 4487.74 - 1943.01 = \mathbf{+₹1,923.60}$.
   - **Delta: ₹0.00.**

---

## 4. Reconciled Accounting Tables (Order, Tranche, Portfolio)

### 4.1 Order-Level Consistency Ledger
Every row satisfies $\text{Gross} - \text{Charges} - \text{Slippage} \equiv \text{Net}$:

| Order ID | Symbol | Gross P&L (₹) | Cash Charges (₹) | Scen A Slip (₹) | Scen A Net (₹) | Closing Cash A (₹) | Scen B Slip (₹) | Scen B Net (₹) | Closing Cash B (₹) |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| `ORD_T1_AXISBANK_1` | AXISBANK | +8,260.00 | 2,248.11 | 969.48 | +5,042.41 | 1,005,042.41 | 973.48 | +5,038.41 | 1,005,038.41 |
| `ORD_T1_SBIN_2` | SBIN | -6,435.60 | 2,233.16 | 969.61 | -9,638.37 | 990,361.63 | 966.48 | -9,635.24 | 990,364.76 |
| `ORD_T2_AXISBANK_3` | AXISBANK | +10,725.00 | 2,251.65 | 969.90 | +7,503.45 | 1,007,503.45 | 975.10 | +7,498.25 | 1,007,498.25 |
| `ORD_T2_SBIN_4` | SBIN | +1,957.00 | 2,240.77 | 969.13 | -1,252.90 | 998,747.10 | 970.08 | -1,253.85 | 998,746.15 |
| `ORD_T3_AXISBANK_5` | AXISBANK | -410.50 | 2,239.35 | 969.58 | -3,619.43 | 996,380.57 | 969.38 | -3,619.23 | 996,380.77 |
| `ORD_T3_SBIN_6` | SBIN | +3,389.75 | 2,243.86 | 969.83 | +176.06 | 1,000,176.06 | 971.47 | +174.42 | 1,000,174.42 |
| `ORD_T4_AXISBANK_7` | AXISBANK | -9,009.00 | 2,229.57 | 969.20 | -12,207.77 | 987,792.23 | 964.84 | -12,203.41 | 987,796.59 |
| `ORD_T4_HDFCBANK_8` | HDFCBANK | +17,363.35 | 2,258.17 | 969.74 | +14,135.44 | 1,014,135.44 | 978.17 | +14,127.01 | 1,014,127.01 |

### 4.2 Tranche-Level Consistency Ledger
Every tranche satisfies $\sum \text{Order Nets} \equiv \text{Tranche Net} \equiv \text{Tranche Gross} - \text{Charges} - \text{Slippage}$:

| Tranche ID | Gross P&L (₹) | Total Charges (₹) | Scen A Slip (₹) | Scen A Net (₹) | Scen A Closing Cash (₹) | Scen B Slip (₹) | Scen B Net (₹) | Scen B Closing Cash (₹) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Tranche 1** | +1,824.40 | 4,481.27 | 1,939.09 | **-4,595.96** | **1,995,404.04** | 1,939.96 | **-4,596.83** | **1,995,403.17** |
| **Tranche 2** | +12,682.00 | 4,492.42 | 1,939.03 | **+6,250.55** | **2,006,250.55** | 1,945.18 | **+6,244.40** | **2,006,244.40** |
| **Tranche 3** | +2,979.25 | 4,483.21 | 1,939.41 | **-3,443.37** | **1,996,556.63** | 1,940.85 | **-3,444.81** | **1,996,555.19** |
| **Tranche 4** | +8,354.35 | 4,487.74 | 1,938.94 | **+1,927.67** | **2,001,927.67** | 1,943.01 | **+1,923.60** | **2,001,923.60** |
| **Total** | **+25,840.00** | **17,944.64** | **7,756.47** | **+138.89** | **8,000,138.89** | **7,769.00** | **+126.36** | **8,000,126.36** |

### 4.3 Consolidated Portfolio & Parent-Fund Equity
- **Scenario A:**
  $$\text{Portfolio Net Realized P\&L} = -4595.96 + 6250.55 - 3443.37 + 1927.67 = \mathbf{+₹138.89}$$
  $$\text{Simulated Closing Cash} = ₹8,000,000.00 + ₹138.89 = \mathbf{₹8,000,138.89}$$
  $$\text{Parent-Fund Equity} = ₹2,112,154.26 + ₹8,000,138.89 = \mathbf{₹10,112,293.15}$$
  - Unreconciled Variance: **₹0.000000**
- **Scenario B:**
  $$\text{Portfolio Net Realized P\&L} = -4596.83 + 6244.40 - 3444.81 + 1923.60 = \mathbf{+₹126.36}$$
  $$\text{Simulated Closing Cash} = ₹8,000,000.00 + ₹126.36 = \mathbf{₹8,000,126.36}$$
  $$\text{Parent-Fund Equity} = ₹2,112,154.26 + ₹8,000,126.36 = \mathbf{₹10,112,280.62}$$
  - Unreconciled Variance: **₹0.000000**

---

## 5. Comparison of Unrounded vs Commercial Half-Up Rounded Paths

| Accounting Level | Metric | Path 1: Unrounded Continuous Arithmetic | Path 2: Commercial Half-Up Rounded Cash Ledger | Variance (Paisa) | Reconciliation Status |
| :--- | :--- | :---: | :---: | :---: | :--- |
| **Portfolio Consolidated** | Gross P&L (₹) | 25,840.000000 | 25,840.00 | ₹0.00 | Identical |
| | Total Cash Charges (₹) | 17,944.639694 | 17,944.64 | < 0.01 | Rounded Half-Up |
| | Scenario A Slippage (₹) | 7,756.467212 | 7,756.47 | < 0.01 | Rounded Half-Up |
| | Scenario A Net P&L (₹) | 138.893094 | 138.89 | < 0.01 | Identical to Paisa |
| | Scenario A Closing Cash (₹)| 8,000,138.893094 | 8,000,138.89 | < 0.01 | Identical to Paisa |
| | Scenario B Slippage (₹) | 7,768.999612 | 7,769.00 | < 0.01 | Rounded Half-Up |
| | Scenario B Net P&L (₹) | 126.360694 | 126.36 | < 0.01 | Identical to Paisa |
| | Scenario B Closing Cash (₹)| 8,000,126.360694 | 8,000,126.36 | < 0.01 | Identical to Paisa |

---

## 6. Verification & Governance Mandate

- **Focused Consistency Tests:** `tests/ml/test_phase5_2_43_order_portfolio_consistency.py` passed 7 of 7 tests in 0.85s.
- **Fail-Safe Mechanism:** Tests are designed to fail if any individual order has an error, even if consolidated totals balance due to offsetting errors.
- **Block 4 Lifecycle State:** `IN_PROGRESS` (Active Session 5 on 2026-11-18; fail-closed premature settlement enforced).
- **Mandatory Controls:** `OBSERVATION_ONLY=true`, `STOCK_BOT_LIVE_BROKER_ENABLED=false`, 5 frozen model hashes preserved, 40-block prospective observation protocol active.
