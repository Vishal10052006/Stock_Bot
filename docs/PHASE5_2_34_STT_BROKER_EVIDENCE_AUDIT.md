# STOCK_BOT — PHASE 5.2.34: STT BROKER EVIDENCE & BILLING UNIT AUDIT

**Author:** Senior Quantitative Portfolio Auditor and Indian Securities Accounting Engineer  
**Date:** November 17, 2026  
**System Clock:** `2026-11-17T12:42:00+05:30`  
**Execution Context:** Linux x86_64 | Python 3.14.4  

---

## 1. Executive Summary & Legal Framework

Under Chapter VII of the Finance (No. 2) Act, 2004, Securities Transaction Tax (STT) is levied on taxable securities transactions entered into on a recognized stock exchange in India.

Phase 5.2.32 and 5.2.33 correctly established that the nearest-rupee rounding rule is governed by **Rule 4 of the Securities Transaction Tax Rules, 2004** (notified vide S.O. 1059(E), September 28, 2004):
> *"Rule 4. Rounding off of tax, etc. — The amount of securities transaction tax, interest and penalty payable, and the amount of refund due, under the provisions of Chapter VII of the Act shall be rounded off to the nearest rupee and, for this purpose, where such amount contains a part of a rupee consisting of paise then, if such part is fifty paise or more, it shall be increased to one rupee and if such part is less than fifty paise it shall be ignored."*

However, Rule 4 specifies *how* an amount is rounded, but does not dictate *at which operational aggregation level* (individual fill, scrip order, side aggregate, or contract note total) rounding must be applied in a broker billing system.

---

## 2. Broker Billing and Aggregation Unit Investigation

### 2.1 The Five Hierarchical Aggregation Levels

In Indian equity cash delivery transactions, there are five potential aggregation levels:

| Level | Description | Unrounded STT (₹) | Rounded STT under Rule 4 (₹) | Operational Billing Status |
| :---: | :--- | :---: | :---: | :--- |
| **Level 1** | **Individual Trade Fill / Order Execution** | 4 legs: 4,999.34; 4,999.47; 5,440.77; 5,424.45 | **₹20,863.00** (4,999 + 4,999 + 5,441 + 5,424) | Informational blotter display only. |
| **Level 2** | **Scrip-Level Delivery Total** | SBIN (Buy+Sell) = 10,440.11; AXIS = 10,423.92 | **₹20,864.00** (10,440 + 10,424) | Clearing member internal ledger level. |
| **Level 3** | **Side-Level Daily Aggregate (Buy vs Sell)** | Buy = 9,998.81; Sell = 10,865.22 | **₹20,864.00** (9,999 + 10,865) | **Standard Contract Note Schedule Level**. |
| **Level 4** | **Combined Contract Note Liability** | Combined = 20,864.03 | **₹20,864.00** (round(20,864.03)) | **Standard Contract Note Total Line**. |
| **Level 5** | **Monthly Clearing Member Exchange Remittance** | Sum of all client transactions in calendar month | Remitted to Central Govt under Sec 100(2) | Exchange-level statutory remittance. |

### 2.2 Published Upstox Tariff & Contract Note Convention
From official published Upstox brokerage documentation and the SEBI Master Circular for Stock Brokers (SEBI/HO/MIRSD/MIRSD-PoD-1/P/CIR/2023/71):
1. **Contract Note Structure:** Under Section 15B of the SEBI Act, 1992 and SEBI Master Circular, a broker issues a single contract note per client per day across each exchange segment.
2. **STT Presentation on Contract Note:** The contract note summarizes delivery turnover separately on the Buy side and Sell side:
   $$\text{STT}_{\text{Buy}} = \text{round}(₹9,998,808.00 \times 0.001) = \text{round}(₹9,998.8080) = \mathbf{₹9,999.00}$$
   $$\text{STT}_{\text{Sell}} = \text{round}(₹10,865,220.00 \times 0.001) = \text{round}(₹10,865.2200) = \mathbf{₹10,865.00}$$
   $$\text{Total STT Payable} = ₹9,999.00 + ₹10,865.00 = \mathbf{₹20,864.00}$$
3. **The Informational Blotter Discrepancy:** When individual trade executions are displayed in trade blotters or web trade confirmations, software typically formats each trade row independently:
   - Buy SBIN: $4,999.3377 \rightarrow ₹4,999.00$
   - Buy AXIS: $4,999.4703 \rightarrow ₹4,999.00$
   - Sell SBIN: $5,440.7724 \rightarrow ₹5,441.00$
   - Sell AXIS: $5,424.4476 \rightarrow ₹5,424.00$
   - Summing these 4 discrete displays yields **₹20,863.00**, producing the **₹1.00 anomaly** against the contract note total (**₹20,864.00**).

---

## 3. Absence of Live Physical Broker Contract Note

### 3.1 Strict Governance Audit Reality
The user prompt mandates:
> *"If actual broker documents are unavailable, classify the ₹20,864 figure as a modeled assumption and do not certify actual settlement."*

Under permanent governance locks:
- `OBSERVATION_ONLY = true`
- `STOCK_BOT_LIVE_BROKER_ENABLED = false`
- **Zero Real Capital Deployed, Zero Live Orders Routed.**

Because no live trading account executed these orders on the NSE exchange floor on November 04 and November 11, 2026:
- **No authentic physical PDF/XML contract note exists** for Block 3.
- No live bank debit or demat delivery instruction slip (DIS) occurred.
- Every price reference represents authentic historical Upstox API v3 market data (`PRICE_REFERENCE_ONLY`).

### 3.2 Formal Audit Classification
1. The **₹20,864.00** figure is formally classified as a **`MODELED_STATUTORY_ASSUMPTION`** based on published Upstox and NSE contract note aggregation conventions.
2. The **₹20,863.00** figure is formally classified as a **`MODELED_TRADE_CONFIRMATION_BLOTTER_SUM`**.
3. **Certification Status:** In strict compliance with audit instructions, **actual physical broker settlement is EXPLICITLY NOT CERTIFIED**. The model reflects verified mathematical and statutory rules, but no actual broker settlement occurred.
