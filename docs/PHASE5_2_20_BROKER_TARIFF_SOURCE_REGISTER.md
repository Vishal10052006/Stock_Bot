# PHASE 5.2.20 — BROKER TARIFF SOURCE REGISTER & REGULATORY CITATIONS

## 1. Overview
To ensure compliance with quantitative audit standards and institutional governance, all broker tariff models evaluated in STOCK_BOT must be mapped to verifiable public tariff disclosures, regulatory circulars, and primary documentation.

This register documents the empirical sources, official URLs, effective dates, and statutory fee structures for all four evaluated execution scenarios.

---

## 2. Broker Tariff Register & Citations

### 2.1 Scenario A: Discount Zero-Brokerage (e.g. Zerodha Broking Limited / Groww)
- **Broker Entity**: Zerodha Broking Limited (SEBI Reg. INZ000031633; CDSL DP ID 12081600).
- **Official Tariff Documentation**:
  - Pricing Page: [https://zerodha.com/charges/](https://zerodha.com/charges/)
  - DP Charges Schedule: [https://support.zerodha.com/category/trading-and-markets/charges-at-zerodha/articles/what-are-dp-charges](https://support.zerodha.com/category/trading-and-markets/charges-at-zerodha/articles/what-are-dp-charges)
- **Effective Date**: Current schedule revised and effective as of October 2024 (CDSL revised base tariff circular CDSL/OPS/DP/POLCY/2024/499).
- **Delivery Brokerage**: ₹0.00 (Zero brokerage on equity delivery).
- **Depository Participant Fee**: ₹13.50 + 18% GST = **₹15.93 per ISIN debit**.
  - CDSL Base Fee: ₹3.50
  - Broker Markup: ₹10.00
  - GST (18% on ₹13.50): ₹2.43
- **Verification Status**: `VERIFIED_OFFICIAL_BROKER_TARIFF`.

---

### 2.2 Scenario B: Flat ₹20 Discount Broker (e.g. Angel One Ltd / Upstox / RKSV Securities)
- **Broker Entity**: Angel One Limited (SEBI Reg. INZ000161534; CDSL DP ID 12033200) / Upstox.
- **Official Tariff Documentation**:
  - Angel One Brokerage: [https://www.angelone.in/brokerage-charges](https://www.angelone.in/brokerage-charges)
  - Upstox Pricing: [https://upstox.com/pricing/](https://upstox.com/pricing/)
- **Effective Date**: Effective November 2024 following uniform exchange transaction charge circulars.
- **Delivery Brokerage**: Flat ₹20 per executed order (or 0.1% whichever is lower). On 24 total trades (12 buys + 12 sells), Total Pre-Tax Brokerage = **₹480.00**.
  - Brokerage GST (18% on ₹480): ₹86.40.
- **Depository Participant Fee**: ₹20.00 + 18% GST = **₹23.60 per ISIN debit**.
  - CDSL Base Fee: ₹3.50
  - Broker Markup: ₹16.50
  - GST (18% on ₹20.00): ₹3.60
- **Verification Status**: `VERIFIED_OFFICIAL_BROKER_TARIFF`.

---

### 2.3 Scenario C: Institutional Direct Market Access (DMA) & Custody
- **Broker Entity**: Institutional Custodial Participant / Primary Clearing Member (PCM) (e.g., Orbis, Edelweiss Custodial Services, Nuvama).
- **Tariff Documentation & Classification**:
  - Unlike retail brokers, institutional clearing and custody tariffs are governed by private **Master Custody Agreements (MCA)** and **Schedules of Charges** negotiated bilaterally based on Assets Under Custody (AUC) and monthly turnover.
  - **Audit Classification**: Explicitly designated as `ILLUSTRATIVE_INSTITUTIONAL_ASSUMPTION`.
- **Delivery Brokerage**: 3.0 bps on executed turnover (₹3,607.09 pre-tax on ₹1.20 Cr turnover).
  - Brokerage GST (18%): ₹649.28.
- **Depository Participant Fee**: Modeled at ₹4.2373 + 18% GST = **₹5.00 flat per ISIN debit**.
  - CDSL Base Fee: ₹3.50
  - Custodian Net Markup: ₹0.7373
  - GST (18% on ₹4.24): ₹0.7627
- **Verification Status**: `ILLUSTRATIVE_INSTITUTIONAL_ASSUMPTION` (Documented institutional benchmark).

---

### 2.4 Scenario D: Traditional Full-Service Broker (e.g. ICICI Direct / HDFC Securities)
- **Broker Entity**: ICICI Securities Limited (SEBI Reg. INZ000183631) / HDFC Securities Limited.
- **Official Tariff Documentation**:
  - ICICI Direct Classic Brokerage Plan: [https://www.icicidirect.com/pricing](https://www.icicidirect.com/pricing)
  - HDFC Securities Standard Tariff: [https://www.hdfcsec.com/products-pricing/brokerage-charges](https://www.hdfcsec.com/products-pricing/brokerage-charges)
- **Effective Date**: Standard retail classic card (non-prepaid / non-prime card).
- **Delivery Brokerage**: 30.0 bps (0.30%) on turnover (₹36,051.61 pre-tax on ₹1.20 Cr turnover).
  - Brokerage GST (18%): ₹6,489.29.
- **Depository Participant Fee**: ₹25.00 + 18% GST = **₹29.50 per ISIN debit**.
  - CDSL Base Fee: ₹3.50
  - Broker Markup: ₹21.50
  - GST (18% on ₹25.00): ₹4.50
- **Verification Status**: `VERIFIED_OFFICIAL_BROKER_TARIFF`.

---

## 3. Statutory Regulatory Citations & Levies

All scenarios share identical statutory direct and exchange charges:

1. **Securities Transaction Tax (STT)**:
   - Act: Finance (No. 2) Act, 2004 read with Finance Act, 2023.
   - Delivery Equity: **0.10% (10 bps)** on purchase and **0.10% (10 bps)** on sale of equity shares.
   - Total STT on portfolio: **₹24,048.62** (20.0 bps round-trip).
2. **Stamp Duty**:
   - Act: Indian Stamp Act, 1899 as amended by Part I of Chapter IV of Finance Act, 2019 (effective 1 July 2020).
   - Rate: **0.015% (1.5 bps)** on buy turnover only.
   - Total Stamp Duty on portfolio: **₹1,803.65**.
3. **NSE Exchange Transaction Charges**:
   - Exchange Circular: NSE/INSP/64253 dated September 27, 2024 (standardized flat exchange fee).
   - Equity Cash Segment Rate: **0.00297% (₹2.97 per lakh)** plus ₹0.10 per lakh Investor Protection Fund Trust (IPFT) = **0.00307% (3.07 bps)**.
   - Total NSE Charges on portfolio: **₹738.29** pre-tax.
4. **SEBI Turnover Fee**:
   - SEBI Circular: SEBI/HO/MRD/DSA/CIR/P/2021/33.
   - Rate: **₹10 per crore (0.0001% / 0.1 bps)**.
   - Total SEBI Fee on portfolio: **₹24.05** pre-tax.
5. **Goods and Services Tax (GST)**:
   - CGST / SGST Act 2017: **18.0%** levied strictly on taxable services (Brokerage + Exchange Fees + SEBI Fees + DP Charges).

---

## 4. Source Registration Summary Table

| Broker / Provider | Segment / Model | Official Source URL | Effective Status |
| :--- | :--- | :--- | :--- |
| **Zerodha** | Discount Zero Brokerage | `https://zerodha.com/charges/` | Verified & Current |
| **Angel One** | Flat ₹20 Broker | `https://www.angelone.in/brokerage-charges` | Verified & Current |
| **Upstox** | Flat ₹20 Broker | `https://upstox.com/pricing/` | Verified & Current |
| **ICICI Direct** | Full-Service Classic | `https://www.icicidirect.com/pricing` | Verified & Current |
| **HDFC Securities** | Full-Service Standard | `https://www.hdfcsec.com/products-pricing/brokerage-charges` | Verified & Current |
| **Institutional DMA** | Custody / PCM Model | Schedule of Charges (Bilateral MCA) | Illustrative Assumption |
| **CDSL** | Depository Core Base | CDSL Circular CDSL/OPS/DP/POLCY/2024/499 | Statutory Depository Base |
| **NSE India** | Exchange Charges | NSE Circular NSE/INSP/64253 | Standardized Flat Tariff |
| **SEBI** | Regulatory Turnover Fee | SEBI/HO/MRD/DSA/CIR/P/2021/33 | Statutory Authority |
