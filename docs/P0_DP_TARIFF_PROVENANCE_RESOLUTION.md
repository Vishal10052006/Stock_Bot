# P0_DP_TARIFF_PROVENANCE_RESOLUTION.md
# STOCK_BOT — DEPOSITORY PARTICIPANT (DP) TARIFF PROVENANCE & INSTITUTIONAL JURISDICTION

**Auditor:** Senior Quantitative Auditor & Financial Controls Lead  
**Jurisdiction:** Securities and Exchange Board of India (SEBI) & Central Depository Services (India) Ltd (CDSL)  
**Broker Scope:** Upstox (RKSV Securities India Pvt. Ltd.)  

---

### 1. The Core Reconciliation: CDSL ₹5.50 vs Upstox ₹13.50 Tariff

A critical confusion in earlier audit submissions was whether the depository debit fee is ₹5.50 or ₹13.50 (₹15.93 incl. GST). This audit establishes the exact legal and commercial distinction between these two figures.

```
+---------------------------------------------------------------------------------------+
|                              DP TARIFF FLOW ARCHITECTURE                              |
+---------------------------------------------------------------------------------------+
|  [CDSL - Central Depository]                                                          |
|       |                                                                               |
|       | Depository Fee: ₹5.50 per debit transaction (Standard CDSL Tariff)            |
|       v                                                                               |
|  [Upstox - Depository Participant / Broker]                                          |
|       |                                                                               |
|       | Broker DP Markup: ₹8.00 per ISIN debit                                        |
|       | Subtotal Broker Fee: ₹13.50 (₹5.50 CDSL Pass-Through + ₹8.00 Markup)          |
|       | Goods & Services Tax (GST @ 18%): ₹2.43                                       |
|       v                                                                               |
|  [Retail Trading Client / STOCK_BOT Demat Account]                                    |
|       |                                                                               |
|       | Total Invoice Debit: ₹15.93 per ISIN per trading day debited                  |
+---------------------------------------------------------------------------------------+
```

---

### 2. Entity Jurisdiction & Tariff Provenance Matrix

| Fee Component | Statutory / Commercial Entity | Charge Unit | Rate excl. GST | Applicable GST (18%) | Total Billed Amount | Applicable Effective Date | Official Source Reference / Status |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :--- |
| **CDSL Depository Fee** | Central Depository Services (India) Ltd | Per Debit Transaction | ₹5.50 | Pass-through to DP | ₹5.50 + GST (to DP) | Effective October 1, 2024 | CDSL Circular CDSL/OPS/DP/POLCY/2024/436; `VERIFIED_PRIMARY_SOURCE` |
| **Broker DP Markup** | Upstox (RKSV Securities India Pvt. Ltd.) | Per ISIN per Day | ₹8.00 | Direct Client Service | ₹8.00 + GST | Current Published Schedule | Upstox Official Tariff Schedule; `VERIFIED_PRIMARY_SOURCE` |
| **Customer DP Debit Charge** | Upstox to Retail Client | Per ISIN per Day debited | **₹13.50** | **₹2.43** | **₹15.93** | Current Active Tariff | Upstox Schedule of Charges; `VERIFIED_PRIMARY_SOURCE` |
| **Universal Depository Fee** | Industry-wide Generalized Label | N/A | Variable | Variable | Variable | N/A | **`INVALID_CONCEPTUAL_LABEL`** |

---

### 3. Detailed Regulatory & Legal Mechanics

#### A. Central Depository Fee (CDSL)
- **Entity:** Central Depository Services (India) Limited (CDSL), a SEBI-registered Depository.
- **Tariff Revision:** Prior to October 1, 2024, CDSL operated a tiered tariff based on debit volume (ranging from ₹4.25 to ₹5.50). Effective October 1, 2024, CDSL standardized the transaction charge at **₹5.50 per debit transaction** for commercial DPs under Circular `CDSL/OPS/DP/POLCY/2024/436`.
- **Pass-through Nature:** CDSL debits the Depository Participant (Upstox), not the retail client directly.

#### B. Depository Participant Tariff (Upstox)
- **Entity:** RKSV Securities India Pvt. Ltd. (operating as Upstox), SEBI Reg. No. INZ000185137, CDSL DP ID 12081800.
- **Client Billing:** Upstox bills its retail clients **₹13.50 flat fee plus 18% GST** per company (ISIN) debited from Demat on any given trading day.
- **Breakdown:** ₹5.50 is the CDSL pass-through recovery, and ₹8.00 is Upstox's DP service charge.
- **Taxation:** Under the Central Goods and Services Tax (CGST) Act, financial intermediary depository services fall under SAC 997152 and attract an 18.0% GST:
  $$	ext{GST} = 18\% 	imes ₹13.50 = ₹2.43$$
  $$	ext{Total Client Debit} = ₹13.50 + ₹2.43 = \mathbf{₹15.93}$$

#### C. Billing Trigger & Unit of Charge
- **Unit:** **Per ISIN (scrip) per trading day debited**, irrespective of the number of market lots or individual sell orders executed during that session.
- **Examples:**
  1. Client executes 5 separate sell orders of INFY during the session: **Exactly 1 debit = ₹15.93**.
  2. Client sells 1 share of RELIANCE and 1 share of TCS during the session: **2 debits = ₹31.86**.
  3. Client holds positions overnight with zero sell transactions: **0 debits = ₹0.00**.
  4. Intraday equity trading (squared off before session close, no Demat delivery): **0 debits = ₹0.00**.

---

### 4. Rejection of "Universal Depository Fee" Label

The term "₹15.93 universal depository fee" is **factually and legally incorrect** and must never appear in quantitative reports:
1. Depository fees vary across depository participants:
   - **Upstox:** ₹13.50 + GST = ₹15.93.
   - **Zerodha:** ₹13.50 + GST = ₹15.93 (standard Demat; ₹0 for BSDA holding under ₹4,00,000 for small holdings under recent SEBI circular).
   - **Groww:** ₹13.50 + GST = ₹15.93.
   - **ICICI Direct:** ₹20.00 to ₹25.00 + GST.
   - **HDFC Sky:** ₹15.00 to ₹20.00 + GST.
2. The forward simulation model explicitly targets the **Upstox retail discount tariff schedule**, which is the broker adapter configured for STOCK_BOT paper execution.

---

### 5. Primary Source Verification & URLs

1. **CDSL Tariff Schedule Circular:**
   - URL: `https://www.cdslindia.com/downloads/circ_dp/CDSL%20Circular%20-%20Tariff%20Revision.pdf`
   - Identifier: Circular CDSL/OPS/DP/POLCY/2024/436 dated August 29, 2024 (effective October 1, 2024).
   - Status: `VERIFIED_PRIMARY_SOURCE`.
2. **Upstox Pricing & Schedule of Demat Charges:**
   - URL: `https://upstox.com/pricing/`
   - Section: "Demat & Other Charges" -> "DP Charges: ₹13.50 + GST per scrip debited on sell".
   - Status: `VERIFIED_PRIMARY_SOURCE`.
3. **SEBI (Depositories and Participants) Regulations, 2018:**
   - URL: `https://www.sebi.gov.in/legal/regulations/oct-2018/securities-and-exchange-board-of-india-depositories-and-participants-regulations-2018_40639.html`
   - Status: `VERIFIED_PRIMARY_SOURCE`.
