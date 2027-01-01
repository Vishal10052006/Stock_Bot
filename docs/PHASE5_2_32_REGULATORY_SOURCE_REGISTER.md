# STOCK_BOT — PHASE 5.2.32: REGULATORY & TARIFF SOURCE REGISTER
## Authoritative Legal Statutes, Exchange Circulars, Depository Schedules & Tax Mandates

**Audit Phase:** Phase 5.2.32  
**Audit Date:** November 17, 2026  
**Auditor:** Senior Indian Securities Tax Auditor & Regulatory Compliance Specialist  
**Verification Standard:** Primary Statutory Documents, Gazetted Rules & Exchange Circulars  

---

## 1. CENTRAL GOVERNMENT TAXES & STATUTORY LEVIES

### 1.1 Securities Transaction Tax (STT)
- **Governing Statute:** Chapter VII of the Finance (No. 2) Act, 2004 (23 of 2004), as amended.
- **Statutory Authority:** Central Board of Direct Taxes (CBDT), Department of Revenue, Ministry of Finance.
- **Substantive Charging Section:** Section 98, Table of Rates of STT:
  - **Item 1 (Purchase of Equity Delivery):** "Purchase of an equity share in a company or a unit of an equity oriented fund, entered into in a recognized stock exchange and settled by actual delivery" $\rightarrow$ **Rate: 0.10% (10.0 bps) payable by purchaser**.
  - **Item 2 (Sale of Equity Delivery):** "Sale of an equity share in a company or a unit of an equity oriented fund, entered into in a recognized stock exchange and settled by actual delivery" $\rightarrow$ **Rate: 0.10% (10.0 bps) payable by seller**.
- **Historical Amendment Status:** The Finance (No. 2) Act, 2024 (effective October 1, 2024) increased rates on equity futures to 0.02% and equity options premium to 0.10%, but **retained cash delivery STT at 0.10% on both purchase and sale**.

### 1.2 Statutory STT Rounding Provision (Rule 4)
- **Governing Rule:** **Rule 4 of the Securities Transaction Tax Rules, 2004** (notified vide S.O. 1059(E), dated September 28, 2004).
- **Statutory Rule Text:**
  > *"Rule 4. Rounding off of value of taxable securities transaction, securities transaction tax, etc. — The value of taxable securities transaction, the amount of securities transaction tax, interest and penalty payable, and the amount of refund due, under the provisions of Chapter VII of the Act shall be rounded off to the nearest rupee and, for this purpose, where such amount contains a part of a rupee consisting of paise then, if such part is fifty paise or more, it shall be increased to one rupee and if such part is less than fifty paise, it shall be ignored."*
- **Audit Correction:** Supersedes the accidental citation of "Rule 7" in Phase 5.2.31.

### 1.3 Stamp Duty
- **Governing Statute:** Indian Stamp Act, 1899 (2 of 1899), as amended by Part I of Chapter IV of the Finance Act, 2019 (7 of 2019), read with the Indian Stamp (Collection of Stamp-Duty through Stock Exchanges, Clearing Corporations and Depositories) Rules, 2019.
- **Effective Date:** July 1, 2020.
- **Applicable Schedule:** Schedule I, Article 56A:
  - **Equity Delivery (Transfer of Dematerialised Securities):** **0.015% (1.5 bps)** on purchase notional turnover.
  - **Applicability:** Payable by buyer only; sale transactions are legally exempt.

---

## 2. EXCHANGE & MARKET INFRASTRUCTURE CHARGES

### 2.1 NSE Transaction Charges (Cash Market)
- **Governing Authority:** National Stock Exchange of India Limited (NSE).
- **Authoritative Circular:** **NSE Circular NSE/FA/73061**, dated February 27, 2026, effective **March 1, 2026**.
- **Tariff Structure:**
  - Cash Market Delivery Transaction Charge: **₹306.99 per crore** of turnover per side (**0.0030699% / 0.30699 bps**).
  - Levied on both buy and sell legs; taxable under GST at 18.0%.

### 2.2 Investor Protection Fund Trust (IPFT) Contribution
- **Governing Authority:** National Stock Exchange Investor Protection Fund Trust.
- **Authoritative Circular:** **NSE Circular NSE/FA/73061**, effective **March 1, 2026**.
- **Tariff Structure:**
  - IPFT Contribution: **₹0.01 per crore** of turnover per side (**0.00000001 / 0.00001 bps**).
  - Levied on both buy and sell legs; taxable under GST at 18.0%.
  - Total charge on ₹20,864,028.00 turnover: **₹0.02** (₹0.005 per leg).

### 2.3 SEBI Turnover Regulatory Fees
- **Governing Authority:** Securities and Exchange Board of India (SEBI).
- **Authoritative Regulation:** SEBI (Payment of Fees) (Amendment) Regulations, 2021, Gazette Notification **SEBI/LAD-NRO/GN/2021/13**, dated May 5, 2021, effective **June 1, 2021**.
- **Tariff Structure:**
  - Regulatory Turnover Fee: **₹10.00 per crore** of turnover per side (**0.0001% / 0.0100 bps**).
  - Levied on all purchase and sale turnover; taxable under GST at 18.0%.

---

## 3. GOODS & SERVICES TAX (GST)

- **Governing Statutes:**
  - Central Goods and Services Tax Act, 2017 (CGST Act, Section 31 & Rule 46)
  - Integrated Goods and Services Tax Act, 2017 (IGST Act)
  - State Goods and Services Tax Acts, 2017 (SGST Acts)
- **Applicable Rate:** **18.0%** (CGST 9% + SGST 9%, or IGST 18%).
- **Taxable Services Base:**
  $$\text{Taxable Base} = \text{Brokerage} + \text{DP Charges} + \text{NSE Charges} + \text{IPFT} + \text{SEBI Fee}$$
- **Statutory Non-Applicability:** Sovereign taxes (STT and Stamp Duty) are legally excluded from GST.

---

## 4. DEPOSITORY PARTICIPANT (DP) CHARGES

- **Governing Authority:** Central Depository Services (India) Limited (CDSL).
- **Authoritative Schedule:** CDSL Revised Tariff Schedule (Circular CDSL/OPS/DP/POLCY/2024/491).
- **Tariff Structure:**
  - **CDSL Official Depository Fee:** ₹5.50 per debit (or ₹10.00 base).
  - **Upstox Standard Published Schedule:** **₹20.00 per scrip per day** (₹18.50 Upstox DP + ₹1.50 CDSL/convenience) on sell delivery.
  - **Baseline Scenario:** **₹13.50 per scrip** (₹10.00 CDSL base + ₹3.50 DP fee).
  - Taxable under GST at 18.0%.

---

## 5. BROKERAGE CHARGES

- **Governing Entity:** Upstox (RKSV Securities India Private Limited).
- **Tariff Schedules:**
  - **Upstox Standard Public Schedule:** **₹20.00 or 2.5% (whichever is lower)** per executed order for Equity Delivery. (For ₹5M legs, ₹20.00 applies).
  - **Baseline Scenario:** **₹0.00** (Zero delivery brokerage benchmark).
  - Taxable under GST at 18.0%.

---

## 6. MODELED SLIPPAGE (SIMULATION PARAMETER)

- **Nature:** Algorithmic simulation assumption (`PRICE_REFERENCE_ONLY`).
- **Scenarios:**
  - Standard Large-Cap Baseline: **5.0 bps per side** (10.0 bps roundtrip).
  - Historical Reverse-Engineered Baseline: **4.85 bps per side** (9.7 bps roundtrip).

**Certified by:**  
Senior Indian Securities Tax Auditor  
*Regulatory Compliance & Financial Systems Engineering Group*  
November 17, 2026
