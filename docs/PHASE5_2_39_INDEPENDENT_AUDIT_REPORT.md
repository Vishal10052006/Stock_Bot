# PHASE 5.2.39 INDEPENDENT AUDIT REPORT: SLIPPAGE EQUIVALENCE & SIMULATED CASH CLASSIFICATION

**Phase:** STOCK_BOT — Phase 5.2.39  
**Audit Date:** 2026-11-18T14:28:00+05:30  
**Lead Auditor:** Senior Quantitative Auditor, Indian Equity Brokerage Compliance Specialist & Portfolio Accounting Engineer  
**System Status:** OBSERVATION_ONLY | Broker Offline (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)  
**Scope:** Test of claimed slippage equivalence, establishment of authoritative accounting basis, and regulatory correction of simulated cash terminology.

---

## 1. Executive Summary & Audit Mandate

Phase 5.2.38 certified the exact arithmetic of Tranche 4 and confirmed that modeled slippage was not double-counted. In this phase, an audit was conducted into:
1. Whether turnover-based execution-price slippage ($Q \times [P_{\text{entry}} \times 0.000485 + P_{\text{exit}} \times 0.000485]$) is mathematically identical to the fixed-notional cost assumption of ₹1,940.00 per tranche;
2. Establishing the authoritative demarcation between Basis A (reference-price accounting) and Basis B (turnover-adjusted execution-price accounting);
3. Rigorously correcting cash balance terminology to eliminate claims of physical demat settlement, ensuring full regulatory compliance with simulated execution standards (`PRICE_REFERENCE_ONLY`).

---

## 2. Testing the Claimed Slippage Equivalence

### 2.1 The Mathematical Model
Under standard market-impact modeling:
- A one-way slippage rate of $4.85 \text{ bps}$ ($0.000485$) is applied to entry and exit transactions.
- On entry (BUY), the simulated buyer pays above reference close:
  $$P_{\text{entry, exec}} = P_{\text{entry}} \times (1 + 0.000485)$$
- On exit (SELL), the simulated seller receives below reference close:
  $$P_{\text{exit, exec}} = P_{\text{exit}} \times (1 - 0.000485)$$
- The actual price-adjustment slippage cost incurred across the trade is:
  $$\text{Actual Slippage} = Q \times (P_{\text{entry}} \times 0.000485 + P_{\text{exit}} \times 0.000485) = (\text{Entry Notional} + \text{Exit Notional}) \times 0.000485$$

### 2.2 Trade-by-Trade Forensic Audit (All 4 Tranches, 8 Symbols)

| Tranche | Symbol | Shares ($Q$) | Entry Ref (₹) | Exit Ref (₹) | Entry Exec (₹) | Exit Exec (₹) | Entry Slip (₹) | Exit Slip (₹) | Actual Slip (₹) | Fixed Slip (₹) | Delta (₹) | Gross P&L (₹) |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Tranche 1** | AXISBANK | 826.446281 | 1,210.00 | 1,220.00 | 1,210.586850 | 1,219.408300 | 485.000000 | 489.008264 | 974.008264 | 970.00 | +4.008264 | +8,264.462810 |
| **Tranche 1** | SBIN | 1038.421599 | 963.00 | 956.80 | 963.467055 | 956.335952 | 485.000000 | 481.877466 | 966.877466 | 970.00 | -3.122534 | -6,438.213915 |
| *Subtotal* | **Tranche 1** | | | | | | **970.000000** | **970.885731** | **1,940.885731** | **1,940.00** | **+0.885731** | **+1,826.248895** |
| **Tranche 2** | AXISBANK | 825.082508 | 1,212.00 | 1,225.00 | 1,212.587820 | 1,224.405875 | 485.000000 | 490.202145 | 975.202145 | 970.00 | +5.202145 | +10,726.072607 |
| **Tranche 2** | SBIN | 1030.927835 | 970.00 | 971.90 | 970.470450 | 971.428628 | 485.000000 | 485.950000 | 970.950000 | 970.00 | +0.950000 | +1,958.762887 |
| *Subtotal* | **Tranche 2** | | | | | | **970.000000** | **976.152145** | **1,946.152145** | **1,940.00** | **+6.152145** | **+12,684.835494** |
| **Tranche 3** | AXISBANK | 821.355236 | 1,217.50 | 1,217.00 | 1,218.090488 | 1,216.409755 | 485.000000 | 484.800821 | 969.800821 | 970.00 | -0.199179 | -410.677618 |
| **Tranche 3** | SBIN | 1043.187982 | 958.60 | 961.85 | 959.064921 | 961.383503 | 485.000000 | 486.644325 | 971.644325 | 970.00 | +1.644325 | +3,390.360943 |
| *Subtotal* | **Tranche 3** | | | | | | **970.000000** | **971.445146** | **1,941.445146** | **1,940.00** | **+1.445146** | **+2,979.683325** |
| **Tranche 4** | AXISBANK | 819.672131 | 1,220.00 | 1,209.00 | 1,220.591700 | 1,208.413635 | 485.000000 | 480.627049 | 965.627049 | 970.00 | -4.372951 | -9,016.393443 |
| **Tranche 4** | HDFCBANK | 1453.382748 | 688.05 | 700.00 | 688.383704 | 699.660500 | 485.000000 | 493.423443 | 978.423443 | 970.00 | +8.423443 | +17,367.923843 |
| *Subtotal* | **Tranche 4** | | | | | | **970.000000** | **974.050492** | **1,944.050492** | **1,940.00** | **+4.050492** | **+8,351.530400** |
| **Total** | **Consolidated**| | | | | | **3,880.000000**| **3,892.533514**| **7,772.533514** | **7,760.00** | **+12.533514**| **+25,842.298114** |

### 2.3 Key Audit Finding: Non-Equivalence Proven
The actual turnover-based slippage does **not** equal ₹1,940.00 per tranche or ₹7,760.00 consolidated:
- **Actual Turnover-Based Slippage:** **₹7,772.53**
- **Fixed-Notional Assumption:** **₹7,760.00**
- **Slippage Delta:** **+₹12.53**

**Mathematical Proof of Delta:**
Because entry notional is fixed at ₹1,000,000.00 per symbol, entry slippage is always exactly ₹485.00 per order ($8 \times ₹485.00 = ₹3,880.00$). Exit notional, however, reflects capital plus gross realized P&L:
$$\text{Exit Notional} = \text{Entry Notional} + \text{Gross Realized P\&L}$$
$$\text{Actual Exit Slippage} = (\text{Entry Notional} + \text{Gross Realized P\&L}) \times 0.000485$$
$$\text{Actual Slippage} - \text{Fixed Slippage} = \text{Gross Realized P\&L} \times 0.000485$$
$$\Delta = ₹25,842.298114 \times 0.000485 = \mathbf{₹12.533515} \quad (\text{Rounded: } \mathbf{+₹12.53})$$

Rather than forcing an artificial equality, the quantitative framework recognizes this difference as a distinction between **fixed-notional cost parameterization** and **dynamic turnover-based execution modeling**.

---

## 3. Authoritative Accounting Basis vs Alternative Sensitivity Scenario

### 3.1 Basis A: Authoritative Reference-Price Accounting (Preserved Standard)
- **Methodology:** Gross returns are calculated directly on raw exchange closing prices before slippage. Modeled slippage is treated as a fixed-notional parameter ($9.7 \text{ bps}$ on initial deployed capital of ₹2,000,000 per tranche = ₹1,940.00).
- **Validation:** Preserves the calibrated historical baseline, matches regression test invariants, and conserves the certified Policy A balance:
  - Gross Realized P&L: **₹25,842.30**
  - Cash Statutory Charges: **₹17,925.92**
  - Modeled Slippage: **₹7,760.00**
  - Net Realized P&L: **+₹156.36**
  - **Simulated Portfolio Cash Balance:** **₹8,000,156.36**

### 3.2 Basis B: Alternative Execution-Cost Scenario (Dynamic Turnover Sensitivity)
- **Methodology:** Slippage is embedded into execution fill prices ($P_{\text{entry}} \times 1.000485$, $P_{\text{exit}} \times 0.999515$). Gross return on execution prices is ₹18,069.77. Line-item slippage is set to ₹0.00 (preventing double counting).
- **Validation:** Serves as a dynamic execution cost sensitivity model reflecting capital growth turnover:
  - Execution Gross P&L: **₹18,069.77**
  - Cash Statutory Charges: **₹17,925.92**
  - Line-Item Slippage: **₹0.00** (already embedded)
  - Net Realized P&L: **+₹143.83**
  - **Simulated Portfolio Cash Balance:** **₹8,000,143.83** ($\Delta = -₹12.53$)

---

## 4. Regulatory Correction of Cash Terminology

In adherence to regulatory standards governing algorithmic paper trading and simulated backtests:
1. **Purged Legacy Terminology:** All language asserting or implying "physical demat cash", "actual broker-settled cash", "demat sub-account balances", or "clearing corporation settlements" is hereby formally retracted and removed.
2. **Mandatory Standardized Terms:**
   - **`Simulated portfolio cash balance`** (in place of physical cash balance);
   - **`Modeled liquidation proceeds`** (in place of real demat liquidation);
   - **`Reference-price-based closing equity`** (in place of settled bank/broker equity).
3. **Core Governance Lock:** All past, present, and prospective performance records are strictly **`PRICE_REFERENCE_ONLY`**. No contract notes exist, no live orders were submitted, and no real capital was deployed.

---

## 5. Authoritative Four-Tranche Reconciled Simulated Balances

| Tranche ID | Historical Cohort | Simulated Opening Capital (₹) | Modeled Gross P&L (₹) | Cash Statutory Charges (₹) | Modeled Fixed Slippage (₹) | Policy A Net P&L (₹) | Simulated Portfolio Cash Balance (₹) | Modeled Liquidation Proceeds (₹) | Reference-Price Closing Equity (₹) | Regulatory Classification |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Tranche 1** | Cohort 2 | 2,000,000.00 | +1,826.25 | 4,481.48 | 1,940.00 | **-4,595.24** | **1,995,404.76** | 1,995,404.76 | 1,995,404.76 | SIMULATED_PORTFOLIO_CASH |
| **Tranche 2** | Cohort 3 | 2,000,000.00 | +12,684.84 | 4,481.48 | 1,940.00 | **+6,263.35** | **2,006,263.35** | 2,006,263.35 | 2,006,263.35 | SIMULATED_PORTFOLIO_CASH |
| **Tranche 3** | Cohort 4 | 2,000,000.00 | +2,979.68 | 4,481.48 | 1,940.00 | **-3,441.80** | **1,996,558.20** | 1,996,558.20 | 1,996,558.20 | SIMULATED_PORTFOLIO_CASH |
| **Tranche 4** | Cohort 5 | 2,000,000.00 | +8,351.53 | 4,481.48 | 1,940.00 | **+1,930.05** | **2,001,930.05** | 2,001,930.05 | 2,001,930.05 | SIMULATED_PORTFOLIO_CASH |
| **Consolidated**| **Cohorts 2–5**| **8,000,000.00**| **+25,842.30** | **17,925.92** | **7,760.00** | **+156.36** | **8,000,156.36** | **8,000,156.36** | **8,000,156.36** | SIMULATED_PORTFOLIO_CASH |
| **Residual** | | **₹0.00** | **₹0.00** | **₹0.00** | **₹0.00** | **₹0.00** | **₹0.00** | **₹0.00** | **₹0.00** | **ZERO RESIDUAL** |

---

## 6. Governance & Prospective Observation Resumption

- `OBSERVATION_ONLY`: `true`.
- `STOCK_BOT_LIVE_BROKER_ENABLED`: `false`.
- Five candidate models: Frozen with verified SHA-256 hashes.
- Prospective protocol: Mandatory 40 non-overlapping blocks (3/40 settled = 7.5% progress).
- Block 4 status: `IN_PROGRESS` (Session 5 active intraday Nov 18, 2026; fail-closed premature settlement lock enforced).
- **Cessation Directive:** Accounting-phase expansion is concluded. The system resumes frozen prospective observation.
