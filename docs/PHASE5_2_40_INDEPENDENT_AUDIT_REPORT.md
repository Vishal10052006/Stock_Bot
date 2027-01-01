# PHASE 5.2.40 INDEPENDENT AUDIT REPORT: BASIS A/B ROUNDING RECONCILIATION

**Phase:** STOCK_BOT — Phase 5.2.40  
**Audit Date:** 2026-11-18T14:34:00+05:30  
**Lead Auditor:** Senior Quantitative Auditor, Indian Equity Brokerage Compliance Specialist & Portfolio Accounting Engineer  
**System Status:** OBSERVATION_ONLY | Broker Offline (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)  
**Scope:** Reconstruct Basis A and Basis B from raw unrounded source orders, resolve the Basis B 2-paise displayed arithmetic discrepancy, document the Basis A consolidation rounding sequence, and certify zero-residual cash conservation.

---

## 1. Executive Summary & Audit Mandate

In Phase 5.2.39, the distinction between fixed-notional slippage (Basis A) and turnover-based dynamic slippage (Basis B) was established. However, two arithmetic display discrepancies remained:
1. Under Basis B, the narrative reported an execution-price gross of ₹18,069.77 and cash charges of ₹17,925.92, giving an apparent component difference of $18,069.77 - 17,925.92 = \mathbf{₹143.85}$, while the reported net realized P&L was **₹143.83** ($\Delta = -₹0.02$).
2. Under Basis A, displaying rounded aggregate components produced $25,842.30 - 17,925.92 - 7,760.00 = \mathbf{₹156.38}$, whereas the authoritative sum of rounded tranche net P&Ls was **₹156.36** ($\Delta = +₹0.02$).

This audit independently reconstructs both accounting bases from raw unrounded transaction records, proves the exact mathematical origin of each 2-paise variance, and formalizes the authoritative cash conservation standards.

---

## 2. Reconstructed Unrounded Ledger (Basis A & Basis B)

Directly retrieved from order-level records in `docs/PHASE5_2_19_ORDER_LEVEL_COST_LEDGER.csv`:
- Per-tranche unrounded cash statutory friction: $₹4,000.00 \text{ (STT)} + ₹300.00 \text{ (Stamp)} + ₹122.80 \text{ (Exchange)} + ₹4.00 \text{ (SEBI)} + ₹31.86 \text{ (DP)} + ₹22.824 \text{ (GST)} = \mathbf{₹4,481.484000}$.
- Per-tranche fixed-notional slippage (Basis A): $\mathbf{₹1,940.000000}$.

### 2.1 Complete Auditable Tranche Ledger

| Tranche ID | Historical Cohort | Raw Gross P&L (Unrounded) (₹) | Raw Gross P&L (Rounded) (₹) | Cash Charges (Unrounded) (₹) | Fixed Slippage (Basis A) (₹) | Turnover Slippage (Basis B) (Unrounded) (₹) | Basis A Net P&L (Unrounded) (₹) | Basis A Net P&L (Rounded) (₹) | Basis A Closing Cash (₹) | Exec Gross P&L (Basis B) (Unrounded) (₹) | Exec Gross P&L (Basis B) (Rounded) (₹) | Basis B Net P&L (Unrounded) (₹) | Basis B Net P&L (Rounded) (₹) | Basis B Closing Cash (₹) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Tranche 1** | Cohort 2 | +1,826.248895 | +1,826.25 | 4,481.484 | 1,940.00 | 1,940.885731 | -4,595.235105 | **-4,595.24** | **1,995,404.76** | -114.636836 | -114.64 | -4,596.120836 | **-4,596.12** | **1,995,403.88** |
| **Tranche 2** | Cohort 3 | +12,684.835494 | +12,684.84 | 4,481.484 | 1,940.00 | 1,946.152145 | +6,263.351494 | **+6,263.35** | **2,006,263.35** | +10,738.683349 | +10,738.68 | +6,257.199349 | **+6,257.20** | **2,006,257.20** |
| **Tranche 3** | Cohort 4 | +2,979.683325 | +2,979.68 | 4,481.484 | 1,940.00 | 1,941.445146 | -3,441.800675 | **-3,441.80** | **1,996,558.20** | +1,038.238179 | +1,038.24 | -3,443.245821 | **-3,443.25** | **1,996,556.75** |
| **Tranche 4** | Cohort 5 | +8,351.530400 | +8,351.53 | 4,481.484 | 1,940.00 | 1,944.050492 | +1,930.046400 | **+1,930.05** | **2,001,930.05** | +6,407.479908 | +6,407.48 | +1,925.995908 | **+1,926.00** | **2,001,926.00** |
| **Consolidated**| **Cohorts 2–5**| **+25,842.298114**| **+25,842.30** | **17,925.936**| **7,760.00** | **7,772.533514** | **+156.362114** | **+156.36** | **8,000,156.36** | **+18,069.764599**| **+18,069.76** | **+143.828599** | **+143.83** | **8,000,143.83** |

---

## 3. Forensic Resolution of Basis B Discrepancy

In Phase 5.2.39, displayed arithmetic showed:
$$₹18,069.77 - ₹17,925.92 = \mathbf{₹143.85}$$
Whereas reported net realized P&L was **₹143.83**.

### 3.1 Step-by-Step Forensic Deconstruction
1. **Execution Gross P&L Display Error (+₹0.01):**
   - In Phase 5.2.39, execution gross was presented as ₹18,069.77, calculated by subtracting rounded slippage from rounded gross ($25,842.30 - 7,772.53 = 18,069.77$).
   - The true unrounded sum of execution gross is **₹18,069.764599...**, which rounds half-up to **₹18,069.76**.
   - Subtracting cash charges with the true rounded execution gross yields:
     $$₹18,069.76 - ₹17,925.92 = \mathbf{₹143.84} \quad (\text{Correction: } -₹0.01)$$

2. **Tranche 3 Continuous Net Rounding (+₹0.01):**
   - In Tranche 3, unrounded net P&L is:
     $$1,038.238179 - 4,481.484000 = \mathbf{-3,443.245821}$$
     Under commercial half-up rounding, $-3,443.245821... \rightarrow \mathbf{-₹3,443.25}$.
   - However, subtracting independently rounded components gives:
     $$1,038.24 - 4,481.48 = \mathbf{-₹3,443.24} \quad (\text{Difference: } +₹0.01)$$

3. **Per-Tranche Net Sum and Cash Conservation:**
   - Sum of per-tranche rounded net P&Ls:
     $$-4,596.12 + 6,257.20 - 3,443.25 + 1,926.00 = \mathbf{+₹143.83}$$
   - Sum of simulated closing cash balances:
     $$1,995,403.88 + 2,006,257.20 + 1,996,556.75 + 2,001,926.00 = \mathbf{₹8,000,143.83}$$
   - True unrounded consolidated net P&L:
     $$18,069.764599 - 17,925.936000 = \mathbf{+143.828599} \rightarrow \text{Round to paise} = \mathbf{+₹143.83}$$
   - **Conclusion:** **₹143.83** is certified as the mathematically exact and cash-conserving Net P&L for Basis B. The value ₹143.85 was purely a double-rounding artifact.

---

## 4. Forensic Resolution of Basis A Consolidation Presentation

Displayed consolidated components in Phase 5.2.39 produced:
$$₹25,842.30 - ₹17,925.92 - ₹7,760.00 = \mathbf{₹156.38}$$
Whereas the authoritative cash ledger reported **+₹156.36**.

### 4.1 Consolidation Layer Audit

| Layer | Gross P&L (₹) | Cash Charges (₹) | Slippage (₹) | Net P&L Expression | Net P&L (₹) | Closing Cash (₹) | Status & Classification |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| **1. Unrounded Continuous** | 25,842.298114 | 17,925.936000 | 7,760.00 | $25,842.298114 - 17,925.936 - 7,760$ | **+156.362114** | **8,000,156.36** | Continuous unrounded ground truth. Rounds to +156.36. |
| **2. Sum of Rounded Tranches** | 25,842.30 | 17,925.92 | 7,760.00 | $-4,595.24 + 6,263.35 - 3,441.80 + 1,930.05$ | **+156.36** | **8,000,156.36** | **AUTHORITATIVE CASH STANDARD (Policy A)**. Exact zero residual. |
| **3. Rounded Components (Sum Charges)** | 25,842.30 | 17,925.92 | 7,760.00 | $25,842.30 - 17,925.92 - 7,760.00$ | **+156.38** | 8,000,156.38 | **DISPLAY-ONLY ARTIFACT**. Creates +₹0.02 phantom equity. |
| **4. Rounded Components (Agg Charges)** | 25,842.30 | 17,925.94 | 7,760.00 | $25,842.30 - 17,925.94 - 7,760.00$ | **+156.36** | **8,000,156.36** | Aggregate charges rounded form. Converges exactly to +156.36. |

### 4.2 Exact Provenance of the Two-Paise Delta
The difference between Layer 3 ($+₹156.38$) and Layer 2 ($+₹156.36$) originates in Tranches 1 and 2:
- **Tranche 1:** Component subtraction gives $1,826.25 - 4,481.48 - 1,940.00 = \mathbf{-4,595.23}$. True unrounded net is $-4,595.2351... \rightarrow \mathbf{-₹4,595.24}$ ($\Delta = -₹0.01$).
- **Tranche 2:** Component subtraction gives $12,684.84 - 4,481.48 - 1,940.00 = \mathbf{+6,263.36}$. True unrounded net is $+6,263.3515... \rightarrow \mathbf{+₹6,263.35}$ ($\Delta = -₹0.01$).
- **Combined Impact:** Subtracting rounded components understates Tranche 1 loss by ₹0.01 and overstates Tranche 2 gain by ₹0.01, creating +₹0.02 of synthetic display cash ($₹156.38$).

### 4.3 Mandatory Accounting Standard
Component-level display subtraction ($₹156.38$) is strictly prohibited from being labeled as zero-residual. The authoritative quantitative accounting standard is **Policy A: Continuous Net Rounding / Per-Tranche Cash Conservation**, under which:
- Net Realized P&L is **+₹156.36**
- Simulated Portfolio Closing Cash is **₹8,000,156.36**
- **Residual Variance:** **₹0.000000**

---

## 5. Governance & Prospective Observation Resumption

- `OBSERVATION_ONLY`: `true`.
- `STOCK_BOT_LIVE_BROKER_ENABLED`: `false`.
- Five candidate models: Frozen with verified SHA-256 hashes.
- Prospective observation: Mandatory 40 non-overlapping blocks enforced (3/40 settled = 7.5% progress).
- Block 4 lifecycle: Strictly `IN_PROGRESS` (Session 5 active intraday Nov 18, 2026; fail-closed premature settlement lock enforced).
- **Cessation Directive:** All presentation, rounding, and basis reconciliation is complete. The system resumes frozen prospective observation.
