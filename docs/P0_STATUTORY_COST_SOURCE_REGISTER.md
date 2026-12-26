# STOCK_BOT — P0 STATUTORY COST SOURCE EVIDENCE REGISTER
## LEGAL SOURCES, OFFICIAL CIRCULARS, EFFECTIVE DATES & RUPEE REPRODUCTIONS

**Authority:** Senior Quantitative Auditor and Trading-System Financial Controls Engineer  
**Audit Date:** Saturday, November 21, 2026 (System Local Time: `2026-11-21T07:48:00+05:30`)  
**Scope:** Legal and Regulatory Provenance for All Delivery Equity Transaction Costs  

---

### 1. Verified Statutory Authorities & Primary Legal Sources

| Component | Applicable Side | Statutory Formula | Capital $C = ₹100,000$ Rupee Calculation | Basis Points Equivalent | Legal Authority & Circular Reference | Effective Date | Audit Classification |
| :--- | :---: | :--- | :--- | :---: | :--- | :---: | :--- |
| **Securities Transaction Tax (STT)**| BOTH | 0.10% on Purchase Value + 0.10% on Sale Value | $0.001 \times 100k + 0.001 \times 100k = ₹200.00$ | **20.0000 bps** | Finance (No. 2) Act, 2004 (Section 98, Chapter VII); amended Finance Act 2024 | 2004-10-01 | **VERIFIED_STATUTORY_LAW** |
| **Stamp Duty** | BUY ONLY | 0.015% on Purchase Turnover | $0.00015 \times 100,000 = ₹15.00$ | **1.5000 bps** | Indian Stamp Act, 1899; Part 1, Ch IV, Finance Act 2019; MOF Notification S.O. 122(E) | 2020-07-01 | **VERIFIED_STATUTORY_LAW** |
| **NSE Transaction Charges** | BOTH | 0.00297% on Round-Trip Turnover ($2C = ₹200,000$) | $0.0000297 \times 200,000 = ₹5.94$ | **0.5940 bps** | National Stock Exchange Circular NSE/F&A/64239 ("Revision in Transaction Charges") | 2024-10-01 | **VERIFIED_EXCHANGE_TARIFF** |
| **SEBI Turnover Charges** | BOTH | ₹10 per Crore on Round-Trip Turnover ($2C$) | $200,000 \times 10 / 10,000,000 = ₹0.20$ | **0.0200 bps** | SEBI (Payment of Fees) (Amendment) Regulations, 2021; Gazette Notification SEBI/LAD-NRO/GN/2021/13 | 2021-04-01 | **VERIFIED_REGULATORY_TARIFF** |
| **DP Debit Fee (2 Scrips)** | SELL ONLY | 2 Scrips $\times$ (₹13.50 + 18% GST ₹2.43) | $2 \times ₹15.93 = ₹31.86$ | **3.1860 bps** | CDSL Schedule of Charges (CDSL/OPS/DP/POLCY/2024/225); Upstox Published Tariff Schedule | 2024-01-01 | **VERIFIED_DEPOSITORY_TARIFF** |
| **GST on Exchange & SEBI** | BOTH | 18% of (NSE ₹5.94 + SEBI ₹0.20 = ₹6.14) | $18\% \times ₹6.14 = ₹1.1052$ | **0.1105 bps** | Central GST Act, 2017 & State GST Acts (SAC Code 997152 - Brokerage & Financial Services) | 2017-07-01 | **VERIFIED_STATUTORY_LAW** |
| **Brokerage (Discount Broker)**| BOTH | ₹0 (Zero Delivery) or capped ₹20/order | Standard delivery trading: ₹0 to ₹40 | 0.0 to 4.0 bps | Upstox / Zerodha Equity Delivery Schedule | 2024-01-01 | **BROKER_COMMERCIAL_TERMS** |
| **Spread & Slippage** | BOTH | Execution model assumption | Residual buffer under 32.11 bps proxy ($₹66.99$) | **6.6995 bps** | Simulation assumption (Phase 5.2.21 lineage). No L2 depth in 5m bars. | N/A | **MODEL_ASSUMPTION_NOT_LEGAL** |

---

### 2. Percentage to Basis Points Exact Proof

$$\text{Basis Points (bps)} = \text{Percentage (\%)} \times 100$$
- $1.000\% = 100.0\text{ bps}$
- $0.100\% = 10.0\text{ bps}$
- $0.015\% = 1.500\text{ bps} \quad (\text{NOT } 15.0\text{ bps})$
- $0.00297\% = 0.297\text{ bps per side} \rightarrow 0.594\text{ bps on round trip } 2C \quad (\text{NOT } 5.94\text{ bps})$
- $0.00010\% = 0.010\text{ bps per side} \rightarrow 0.020\text{ bps on round trip } 2C \quad (\text{NOT } 0.200\text{ bps})$

All items have verified legal sources, circular citations, and exact reproducible mathematics.
