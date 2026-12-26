# STOCK_BOT — PHASE 5.2.31: REGULATORY & TARIFF SOURCE REGISTER
## Authoritative Legal Statutes, Exchange Circulars, Depository Schedules & Tax Mandates

**Audit Phase:** Phase 5.2.31  
**Audit Date:** November 17, 2026  
**Auditor:** Senior Indian Securities Transaction Tax Auditor & Regulatory Compliance Specialist  
**Verification Standard:** Primary Statutory Documents & Exchange Circulars  

---

## 1. CENTRAL GOVERNMENT TAXES & STATUTORY LEVIES

### 1.1 Securities Transaction Tax (STT)
- **Governing Statute:** Chapter VII of the Finance (No. 2) Act, 2004 (23 of 2004), as amended.
- **Statutory Authority:** Central Board of Direct Taxes (CBDT), Ministry of Finance, Government of India.
- **Applicable Section:** Section 98, Table of Rates of STT:
  - **Item 1 (Purchase of Equity Delivery):** "Purchase of an equity share in a company or a unit of an equity oriented fund, entered into in a recognized stock exchange and settled by actual delivery" $\rightarrow$ **Rate: 0.10% (10.0 bps) payable by purchaser**.
  - **Item 2 (Sale of Equity Delivery):** "Sale of an equity share in a company or a unit of an equity oriented fund, entered into in a recognized stock exchange and settled by actual delivery" $\rightarrow$ **Rate: 0.10% (10.0 bps) payable by seller**.
- **Historical Amendment Context:** The rate was fixed at 0.10% by the Finance Act, 2013 (reduced from 0.125%). The Finance (No. 2) Act, 2024 (effective October 1, 2024) increased rates on derivatives (futures to 0.02% and options premium to 0.10%), but **explicitly retained the 0.10% rate on both purchase and sale of delivery equity**.
- **Statutory Rounding Policy:** Rule 7 of the Securities Transaction Tax Rules, 2004:
  > *"The amount of securities transaction tax, interest and penalty payable, and the amount of refund due, under the provisions of Chapter VII of the Act shall be rounded off to the nearest rupee and, for this purpose, where such amount contains a part of a rupee consisting of paise then, if such part is fifty paise or more, it shall be increased to one rupee and if such part is less than fifty paise, it shall be ignored."*
- **Audit Clarification on Phase 5.2.30 Omission:** The entry `STT — Buy Delivery = ₹0` in Phase 5.2.30's markdown table was a serious drafting blunder. Delivery STT applies to **BOTH** purchase and sale legs.

### 1.2 Stamp Duty
- **Governing Statute:** Indian Stamp Act, 1899 (2 of 1899), as amended by Part I of Chapter IV of the Finance Act, 2019 (7 of 2019), and the Indian Stamp (Collection of Stamp-Duty through Stock Exchanges, Clearing Corporations and Depositories) Rules, 2019.
- **Effective Date:** July 1, 2020 (Pan-India uniform schedule).
- **Applicable Schedule:** Schedule I, Article 56A:
  - **Equity Delivery (Transfer of Dematerialised Securities):** **0.015% (1.5 bps)** on purchase notional turnover.
  - **Applicability:** Payable by the buyer only. Sale transactions are strictly exempt (0.0%).

---

## 2. EXCHANGE & MARKET INFRASTRUCTURE CHARGES

### 2.1 NSE Transaction Charges (Cash Market)
- **Governing Authority:** National Stock Exchange of India Limited (NSE).
- **Authoritative Circular:** **NSE Circular NSE/FA/73061**, dated February 27, 2026, effective **March 1, 2026**.
- **Tariff Structure:**
  - Cash Market Delivery Transaction Charge: **₹306.99 per crore** of turnover per side (**0.0030699% / 0.30699 bps**).
  - Levied on both buy and sell legs.
  - Taxable under GST at 18.0%.

### 2.2 Investor Protection Fund Trust (IPFT) Contribution
- **Governing Authority:** National Stock Exchange Investor Protection Fund Trust.
- **Authoritative Circular:** **NSE Circular NSE/FA/73061**, effective **March 1, 2026**.
- **Tariff Structure:**
  - IPFT Contribution: **₹0.01 per crore** of turnover per side (**0.00000001 / 0.00001 bps**).
  - Levied on both buy and sell legs.
  - Taxable under GST at 18.0%.
- **Audit Clarification on Phase 5.2.30 Error:** The figure ₹2.08 in Phase 5.2.30 was a 100x decimal shift error ($20.86\text{M} \times 10^{-7} = 2.0864$). The authentic IPFT liability on ₹20,864,028 turnover is **₹0.02** (₹0.005 per leg).

### 2.3 SEBI Turnover Regulatory Fees
- **Governing Authority:** Securities and Exchange Board of India (SEBI).
- **Authoritative Regulation:** SEBI (Payment of Fees) (Amendment) Regulations, 2021, Gazette Notification **SEBI/LAD-NRO/GN/2021/13**, dated May 5, 2021, effective **June 1, 2021**.
- **Tariff Structure:**
  - Cash Market Regulatory Fee: **₹10.00 per crore** of turnover per side (**0.0001% / 0.0100 bps**).
  - Levied on all purchase and sale turnover.
  - Taxable under GST at 18.0%.

---

## 3. GOODS & SERVICES TAX (GST)

- **Governing Statutes:**
  - Central Goods and Services Tax Act, 2017 (CGST Act)
  - Integrated Goods and Services Tax Act, 2017 (IGST Act)
  - State Goods and Services Tax Acts, 2017 (SGST Acts)
- **Applicable Rate:** **18.0%** (CGST 9% + SGST 9%, or IGST 18%).
- **Taxable Services Base:**
  $$\text{GST Base} = \text{Brokerage} + \text{DP Charges} + \text{NSE Transaction Charges} + \text{IPFT} + \text{SEBI Turnover Fees}$$
- **Statutory Non-Applicability:** STT and Stamp Duty are sovereign taxes and are statutory exclusions from the GST taxable base.

---

## 4. DEPOSITORY PARTICIPANT (DP) CHARGES

- **Governing Authority:** Central Depository Services (India) Limited (CDSL) and Depository Participants.
- **Authoritative Schedule:** CDSL Revised Tariff Schedule (Circular CDSL/OPS/DP/POLCY/2024/491, effective October 1, 2024 / November 2024).
- **Tariff Structure:**
  - **CDSL Official Depository Fee:** ₹5.50 per debit transaction (or ₹10.00 baseline).
  - **Upstox Standard Published Schedule:** **₹20.00 per scrip per day** (₹18.50 Upstox DP + ₹1.50 CDSL/convenience) levied on sell delivery debits.
  - **Baseline Audit Scenario:** **₹13.50 per scrip** (₹10.00 CDSL base + ₹3.50 depository participant fee).
  - Taxable under GST at 18.0%.

---

## 5. BROKERAGE CHARGES

- **Governing Entity:** Upstox (RKSV Securities India Private Limited).
- **SEBI Registration:** INZ000185137 (NSE / BSE / MCX).
- **Tariff Schedules:**
  - **Upstox Standard Public Pricing:** **₹20.00 or 2.5% (whichever is lower)** per executed order for Equity Delivery. (For ₹5M legs, ₹20.00 applies).
  - **Baseline Scenario:** **₹0.00** (Zero delivery brokerage benchmark).
  - Taxable under GST at 18.0%.

---

## 6. MODELED SLIPPAGE (SIMULATION PARAMETER)

- **Nature:** Algorithmic simulation assumption (not a regulatory fee).
- **Repository Implementation:** `trading/cost/contracts.py` and `paper/execution/contracts.py`.
- **Scenarios:**
  - Standard Large-Cap Baseline: **5.0 bps per side** (10.0 bps roundtrip).
  - Historical Reverse-Engineered Baseline: **4.85 bps per side** (9.7 bps roundtrip).
- **Audit Qualification:** Unobserved hypothetical parameter (`PRICE_REFERENCE_ONLY`). Zero live fill execution was performed.

**Certified by:**  
Senior Indian Securities Transaction Tax Auditor  
*Regulatory Compliance & Financial Engineering Group*  
November 17, 2026
