# PHASE 5.2.20 — DEPOSITORY PARTICIPANT (DP) SCENARIO ARITHMETIC AUDIT

## 1. Executive Summary & Audit Objective
In Phase 5.2.19, an audit finding flagged an apparent arithmetic discrepancy in the summary reporting of Depository Participant (DP) charges. Specifically, the summary table listed:
- **Zero-Brokerage (Zerodha / Groww)**: CDSL Base ₹42.00, Broker Markup ₹120.00, Reported Total DP Fee ₹191.16.
- **Apparent Discrepancy**: $₹42.00 + ₹120.00 = ₹162.00 \neq ₹191.16$.

The primary objective of this audit is to resolve this arithmetic gap, document the exact tax formula applied, provide the complete event-level breakdown across all 12 ISIN debit events, and verify the arithmetic across all four broker scenarios.

---

## 2. Root Cause Analysis: The Embedded 18% GST

The apparent discrepancy was caused by an omission of the **Embedded 18% Goods and Services Tax (GST)** column in the Phase 5.2.19 summary presentation. The underlying execution engine calculated costs using the statutory tax rate, but the visual table only showed pre-tax components against a post-tax total.

### Authoritative DP Cost Formula
$$\text{Pre-Tax Unit Base} = \text{CDSL Base Tariff} + \text{Broker Markup}$$
$$\text{Embedded GST (18\%)} = \text{Pre-Tax Unit Base} \times 0.18$$
$$\text{Final GST-Inclusive DP Fee Per Debit} = \text{Pre-Tax Unit Base} + \text{Embedded GST}$$
$$\text{Total Portfolio DP Cost} = \text{Debit Events} \times \text{Final GST-Inclusive DP Fee Per Debit}$$

Under Indian financial services taxation (Chapter V of the Finance Act, 1994 read with the Central Goods and Services Tax Act, 2017), DP charges for demat debit transactions are classified as taxable banking and financial services subject to **18% GST** (9% CGST + 9% SGST / 18% IGST).

---

## 3. Scenario-by-Scenario Reconciliation

All four portfolio execution scenarios evaluate the identical 12 ISIN debit events resulting from 12 completed equity delivery sales across the six prospective cohorts.

| Parameter | Scenario A: Zero Brokerage (Zerodha / Groww) | Scenario B: Flat ₹20 Broker (Angel One / Upstox) | Scenario C: Institutional DMA (Illustrative Model) | Scenario D: Full-Service (ICICI / HDFC Sec) |
| :--- | :--- | :--- | :--- | :--- |
| **Total ISIN Debit Events** | 12 | 12 | 12 | 12 |
| **CDSL Core Base Tariff (Pre-Tax)** | ₹3.50 / debit | ₹3.50 / debit | ₹3.50 / debit | ₹3.50 / debit |
| **Broker Markup (Pre-Tax)** | ₹10.00 / debit | ₹16.50 / debit | ₹0.7373 / debit | ₹21.50 / debit |
| **Pre-Tax Unit Base** | **₹13.50** | **₹20.00** | **₹4.2373** | **₹25.00** |
| **Embedded 18% GST Per Debit** | **₹2.43** | **₹3.60** | **₹0.7627** | **₹4.50** |
| **Final Unit DP Fee (GST-Inclusive)** | **₹15.93** | **₹23.60** | **₹5.00** | **₹29.50** |
| **Total CDSL Base (12 Debits)** | ₹42.00 | ₹42.00 | ₹42.00 | ₹42.00 |
| **Total Broker Markup (12 Debits)** | ₹120.00 | ₹198.00 | ₹8.85 | ₹258.00 |
| **Total Pre-Tax DP Fee (12 Debits)** | **₹162.00** | **₹240.00** | **₹50.85** | **₹300.00** |
| **Total Embedded DP GST (18%)** | **₹29.16** | **₹43.20** | **₹9.15** | **₹54.00** |
| **Total GST-Inclusive DP Charges** | **₹191.16** | **₹283.20** | **₹60.00** | **₹354.00** |
| **Residual Discrepancy** | **₹0.00 (Zero)** | **₹0.00 (Zero)** | **₹0.00 (Zero)** | **₹0.00 (Zero)** |

---

## 4. Event-Level Audit Ledger (12 ISIN Debit Events)

Every single delivery exit in the portfolio incurs exactly one DP debit event per distinct ISIN per trading day, regardless of share quantity. The event-level ledger is archived at [PHASE5_2_20_DP_EVENT_LEVEL_RECONCILIATION.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_20_DP_EVENT_LEVEL_RECONCILIATION.csv).

Below is the verified audit record for Scenario A (Discount Zero-Brokerage):

| Debit Event | Date | Symbol | CDSL Base (₹) | Broker Markup (₹) | Pre-Tax DP (₹) | GST 18% (₹) | Total DP Fee (₹) | Cumulative Total (₹) |
| :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| 1 | 2026-10-26 | RELIANCE | 3.50 | 10.00 | 13.50 | 2.43 | 15.93 | 15.93 |
| 2 | 2026-10-26 | TCS | 3.50 | 10.00 | 13.50 | 2.43 | 15.93 | 31.86 |
| 3 | 2026-10-28 | INFY | 3.50 | 10.00 | 13.50 | 2.43 | 15.93 | 47.79 |
| 4 | 2026-10-28 | TCS | 3.50 | 10.00 | 13.50 | 2.43 | 15.93 | 63.72 |
| 5 | 2026-10-29 | HDFCBANK | 3.50 | 10.00 | 13.50 | 2.43 | 15.93 | 79.65 |
| 6 | 2026-10-29 | ICICIBANK | 3.50 | 10.00 | 13.50 | 2.43 | 15.93 | 95.58 |
| 7 | 2026-10-30 | ICICIBANK | 3.50 | 10.00 | 13.50 | 2.43 | 15.93 | 111.51 |
| 8 | 2026-10-30 | RELIANCE | 3.50 | 10.00 | 13.50 | 2.43 | 15.93 | 127.44 |
| 9 | 2026-11-02 | HDFCBANK | 3.50 | 10.00 | 13.50 | 2.43 | 15.93 | 143.37 |
| 10 | 2026-11-02 | INFY | 3.50 | 10.00 | 13.50 | 2.43 | 15.93 | 159.30 |
| 11 | 2026-11-03 | RELIANCE | 3.50 | 10.00 | 13.50 | 2.43 | 15.93 | 175.23 |
| 12 | 2026-11-03 | TCS | 3.50 | 10.00 | 13.50 | 2.43 | 15.93 | 191.16 |

---

## 5. Audit Conclusion

1. **Arithmetic Integrity**: With the explicit addition of the embedded GST column, the arithmetic holds to machine precision ($0.00000000$ residual).
2. **Zero Double-Counting**: Embedded DP GST (₹29.16) is strictly segregated from external service GST (₹137.22), ensuring statutory and financial accounting correctness.
3. **Audit Status**: **RESOLVED AND FULLY RECONCILED**.
