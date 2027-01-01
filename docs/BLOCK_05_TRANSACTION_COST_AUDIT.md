# STOCK_BOT — BLOCK 5 INDEPENDENT TRANSACTION-COST AUDIT REPORT
## EVALUATION OF 32.11 BPS SWING FRICTION, STATUTORY LINEAGE & INTRADAY PARITY

**Authority:** Independent Quantitative Validation Lead & Senior Trading-System Auditor  
**Date of Audit:** Friday, November 20, 2026 (System Local Time: `2026-11-20T18:45:00+05:30`)  
**Scope:** Forensic Verification of the 32.11 bps ($0.003211$) Swing Transaction Cost Model  
**Audit Finding:** **TOP-DOWN FIXED ASSUMPTION (NON-EMPIRICAL PLUG-IN) RECONCILED WITH DELIVERY TAX REGIME**

---

### 1. Executive Summary

The reported 32.11 bps ($0.003211$) transaction friction rate applied across Blocks 3, 4, and 5 was subjected to an independent forensic lineage and accounting audit:

1. **Origin & Lineage:** The 32.11 bps figure was first introduced in **Phase 5.2.25 / 5.2.26** (`PHASE5_2_26_RECONCILIATION_REPORT.md` Section 3.2) as a static flat rate for **5-day swing delivery equity trading**, where statutory delivery STT (0.10% buy + 0.10% sell = 20.0 bps on turnover) and demat DP debit charges apply.
2. **The "11.933 bps Spread / Slippage" Origin:** In Phase G.2/G.3 and Block 5 prospective monitoring, an explanatory bridge was authored claiming 32.11 bps consisted of:
   $$\text{Statutory Floor } (8.245\text{ bps}) + \text{Spread } (11.933\text{ bps}) + \text{Slippage } (11.933\text{ bps}) = 32.111\text{ bps}$$
   **CRITICAL AUDIT VERDICT:** The 11.933 bps bid-ask spread and 11.933 bps slippage figures are **NOT empirically calibrated from order book depth or tick execution data**. They were derived as a purely mechanical arithmetic split of the residual between 32.11 bps and the 8.245 bps statutory subtotal:
   $$\frac{32.11 - 8.245}{2} = 11.9325 \approx 11.933\text{ bps}$$
3. **Regime Discrepancy (Delivery vs Intraday):** 
   - The 8.245 bps statutory floor applies strictly to **INTRADAY equity trading** (where STT is 0.025% on sell only, brokerage is ₹20/order, and stamp duty is 0.003%).
   - Swing delivery trading under the Indian Finance Act incurs **0.10% STT on both entry and exit legs** (20 bps total), ₹13.50+GST DP debit charge, 0.015% stamp duty on buy, and zero delivery brokerage at discount brokers.
   - Numerically conflating the swing delivery friction (32.11 bps) with the intraday stress friction (32.25 bps) because their sums are close creates conceptual confusion between two distinct tax and regulatory structures.

---

### 2. Itemized Statutory Cost Reconciliation

| Fee Component | Statutory Rule (SEBI / Finance Act / Stamp Act) | Intraday Base Rate (₹1L Capital) | Swing Delivery Rate (Phase 5.2.26 Model) | Block 4/5 Narrative Bridge (bps) | Empirical Basis |
| :--- | :--- | :---: | :---: | :---: | :--- |
| **Capital Denominator** | Entry Capital $C$ | ₹100,000 | ₹100,000 | ₹100,000 | One-way capital base |
| **Brokerage** | Capped at ₹20 per executed order | 4.000 bps | 0.000 bps (Zero Delivery) | 4.000 bps | Discount broker contract |
| **STT (Securities Tax)** | Intraday: 0.025% Sell; Delivery: 0.10% Both | 2.500 bps | 20.000 bps (0.10% $\times 2$) | 2.500 bps | Statutory statute |
| **Exchange Txn Fee** | NSE Cash: 0.00297% round-trip | 0.594 bps | 0.741 bps (0.00355%) | 0.594 bps | NSE circular |
| **SEBI Turnover Fee** | ₹10 per crore (0.0001% round-trip) | 0.020 bps | 0.021 bps | 0.020 bps | SEBI fee schedule |
| **Stamp Duty** | Stamp Act 2020: 0.003% Intra / 0.015% Delivery | 0.300 bps | 1.500 bps (Buy leg) | 0.300 bps | Stamp Act |
| **DP Charges** | ₹13.50 + GST per ISIN on sell | 0.000 bps | 0.270 bps | 0.000 bps | Depository tariff |
| **GST** | 18% on Services, Brokerage & DP | 0.831 bps | 0.142 bps | 0.831 bps | GST Council |
| **Statutory Subtotal** | **Mandatory Non-Execution Taxes** | **8.245 bps** | **22.674 bps** | **8.245 bps** | **Strict Legal Minimum** |
| **Bid-Ask Spread** | Liquidity crossing friction | 4.000 bps | Included in slippage | **11.933 bps (Assumed)** | **Fixed Assumption** |
| **Slippage & Impact** | Execution delay & auction volatility | 4.000 bps | 9.700 bps (4.85 bps $\times 2$) | **11.933 bps (Assumed)** | **Fixed Assumption** |
| **Total Round-Trip** | **Overall Portfolio Deduction** | **16.25 bps** | **33.41 bps** | **32.11 bps** | **Static Approximation** |

---

### 3. Verification of Return Denominators & Subtraction Mechanics

In `scripts/build_block4_outcome_processing.py`, the net return calculation is implemented as:
```python
net_return = gross_return - TRANSACTION_FRICTION_RATE
```
where `TRANSACTION_FRICTION_RATE = 0.003211`.

- **Audit Evaluation:**
  - This formula deducts a flat 32.11 bps from the percentage return.
  - Mathematically, this assumes that total friction is proportional to the **entry capital $C$**, rather than adjusting for the exit capital $C \times (1 + R_{\text{gross}})$.
  - For a typical 5-day return ($|R_{\text{gross}}| < 5\%$), the difference between entry-capital-based friction ($32.11\text{ bps}$) and exact turnover-based friction ($32.11 \times (2 + R_{\text{gross}})/2$) is less than $0.8\text{ bps}$.
  - This approximation is conservative during losing blocks (deducting slightly more than exact exit turnover) and slightly generous during highly profitable blocks.

---

### 4. Governance Recommendations (Non-Retroactive)

1. **Preserve Historical Settlement Ledger Integrity:** Historical block settlement records (Blocks 1–4) must remain strictly unaltered. Modifying past settled ledgers would corrupt hash chains and violate prospective governance rules.
2. **Empirical Calibration Requirement for Block 6+:** For future prospective cohorts, bid-ask spread and execution slippage should be measured dynamically from authentic 1-minute order book depth snapshots taken at the 09:15:00 Next-Open auction.
3. **Explicit Distinction between Delivery and Intraday:** Do not label the 32.11 bps swing cost as identical to the 32.25 bps intraday stress model. Explicitly document that 32.11 bps represents a conservative flat swing friction approximating NSE delivery taxation and auction crossing spreads.
