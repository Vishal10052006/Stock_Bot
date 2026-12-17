# PHASE 5.2.30 — BROKER TARIFF EVIDENCE & REGULATORY AUDIT
## Empirical Verification of Upstox Fee Schedules, DP Charges, Brokerage Tiers & Taxable Bases

**Audit Phase:** Phase 5.2.30  
**Audit Date:** November 17, 2026  
**Auditor:** Senior Quantitative Auditor and Indian Equity Brokerage Compliance Specialist  
**Evidence Standard:** Strict Regulatory Provenance & Dated Public Documentation  

---

## 1. Overview & Verification Standard

In quantitative evaluation of financial trading models, transaction costs cannot be assumed or asserted without primary source evidence. When simulated strategies claim net profitability, every cost component must be anchored to verifiable regulatory circulars or documented broker fee schedules.

This audit establishes the evidentiary basis for the Upstox equity-delivery tariff as of November 17, 2026, investigates historical inconsistencies in prior reports, and classifies each tariff item by its evidentiary certainty.

> [!IMPORTANT]
> **Audit Rule on Public vs. Account-Specific Tariffs:**  
> A published retail tariff page demonstrates the standard schedule applicable to new retail accounts. It does *not* prove that an existing account enjoys promotional zero-brokerage pricing or negotiated institutional volume discounts. Unless account-specific contract notes or master service agreements are provided, promotional or grandfathered pricing claims are classified as `UNVERIFIED_PROMOTIONAL_CLAIM`.

---

## 2. Upstox Tariff Component Audit

### 2.1 Equity Delivery Brokerage
- **Published Standard Tariff:** ₹20.00 per executed order or 2.5% of trade value (whichever is lower).
- **Taxable Base:** Included in taxable services subject to 18% GST.
- **Historical Promotional Claims:** Prior phases (Phase 5.2.20 through Phase 5.2.28) modeled delivery brokerage as ₹0.00. While Upstox historically ran zero-brokerage campaigns for equity delivery prior to August 2021, current retail terms charge ₹20.00 per executed order.
- **Audit Classification:**
  - Standard Schedule (₹20/order): `VERIFIED_PUBLIC_SCHEDULE`.
  - Zero-Brokerage Tier (₹0.00): `UNVERIFIED_PROMOTIONAL_CLAIM` (retained only as a sensitivity comparison).

### 2.2 Depository Participant (DP) Charges
- **Published Standard Tariff:** ₹20.00 per scrip per day on debit (sell side).
- **Component Breakdown:**
  - CDSL Depository Base Fee: ₹3.50 (under CDSL revised fee circulars).
  - Upstox Depository Participant Markup: ₹16.50.
  - Subtotal (Pre-Tax): **₹20.00 per ISIN debit**.
  - GST (18% on ₹20.00): ₹3.60.
  - Total Debited from Demat Ledger: **₹23.60 per ISIN per day**.
- **Historical Report Discrepancies:**
  - *Phase 5.2.28 Register:* Stated DP charge as ₹18.50 (CDSL ₹5.50 + broker ₹13.00). This reflected an older interim Upstox fee card.
  - *Phase 5.2.28 Execution Script:* Executed trade calculations at ₹13.50 (CDSL ₹3.50 + Zerodha markup ₹10.00 = ₹13.50). This was an erroneous transposition of Zerodha's tariff into an Upstox simulation.
- **Audit Classification:**
  - Standard Upstox DP (₹20.00 + GST): `VERIFIED_PUBLIC_SCHEDULE`.
  - Historical Register (₹18.50): `SUPERSEDED_HISTORICAL_CARD`.
  - Historical Ledger (₹13.50): `DISCOUNT_BROKER_MISMATCH` (Zerodha schedule, invalid for Upstox).

### 2.3 Statutory Exchange & Regulatory Levies
All statutory levies are centrally mandated and apply uniformly across all brokers:
1. **NSE Cash Transaction Charge:**
   - Circular: **`NSE/FA/73061`** (dated February 27, 2026, effective March 1, 2026).
   - Rate: ₹306.99 per crore per side ($0.0030699\% = 0.30699\text{ bps}$).
   - GST: Applicable (18%).
   - Classification: `VERIFIED_STATUTORY_MANDATE`.
2. **Investor Protection Fund Trust (IPFT):**
   - Circular: **`NSE/FA/73061`** (effective March 1, 2026).
   - Rate: ₹0.01 per crore per side ($0.0000001\% = 0.00001\text{ bps}$).
   - GST: Applicable (18%).
   - Classification: `VERIFIED_STATUTORY_MANDATE`.
3. **SEBI Turnover Fee:**
   - Circular: `SEBI/LAD-NRO/GN/2021/13`.
   - Rate: ₹10.00 per crore per side ($0.0001000\% = 0.01000\text{ bps}$).
   - GST: Applicable (18%).
   - Classification: `VERIFIED_STATUTORY_MANDATE`.
4. **Securities Transaction Tax (STT):**
   - Authority: Finance (No. 2) Act, 2024 read with Finance Act, 2023.
   - Rate: 0.10% (10.0 bps / ₹10,000 per crore) on both Buy Notional and Sell Notional.
   - GST: Exempt.
   - Classification: `VERIFIED_STATUTORY_MANDATE`.
5. **Stamp Duty:**
   - Authority: Indian Stamp Act, 1899 as amended by Finance Act, 2019.
   - Rate: 0.015% (1.5 bps / ₹1,500 per crore) on Buy Notional only; Sell side is ₹0.
   - GST: Exempt.
   - Classification: `VERIFIED_STATUTORY_MANDATE`.
6. **Goods & Services Tax (GST):**
   - Authority: CGST / SGST Acts, 2017.
   - Rate: 18.00% strictly on taxable services base:
     $$\text{Taxable Services Base} = \text{Brokerage} + \text{NSE Txn Fee} + \text{IPFT} + \text{SEBI Fee} + \text{DP Charges}$$
   - STT and Stamp Duty are statutory direct taxes and are strictly excluded from the GST base.
   - Classification: `VERIFIED_STATUTORY_MANDATE`.

---

## 3. Evidence Classification Summary Table

| Tariff Component | Applicable Rate | Statutory / Broker Reference | Retrieval / Audit Date | Effective Date | Evidence Classification | Authoritative Source URL |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| Upstox Standard Delivery Brokerage | ₹20 per executed order | Upstox Standard Pricing Schedule | 2026-11-17 | 2021-08-01 | `VERIFIED_PUBLIC_SCHEDULE` | `https://upstox.com/pricing/` |
| Upstox Promotional Delivery Brokerage | ₹0.00 (Zero Delivery) | Grandfathered / Promotional Accounts | 2026-11-17 | Pre-2021 | `UNVERIFIED_PROMOTIONAL_CLAIM`| Internal Assumption |
| Upstox Standard DP Charges | ₹20.00 per scrip / day | CDSL Fee Schedule + Upstox Markup | 2026-11-17 | 2024-11-01 | `VERIFIED_PUBLIC_SCHEDULE` | `https://upstox.com/pricing/` |
| Phase 5.2.28 Register DP Charge | ₹18.50 per ISIN debit | Historical Upstox Schedule | 2026-11-17 | 2023-01-01 | `SUPERSEDED_HISTORICAL_CARD` | `https://upstox.com/pricing/` |
| Phase 5.2.28 Ledger DP Charge | ₹13.50 per ISIN debit | Zerodha DP Schedule (Transposition) | 2026-11-17 | 2024-10-01 | `DISCOUNT_BROKER_MISMATCH` | `https://zerodha.com/charges/` |
| NSE Cash Transaction Charge | ₹306.99 per crore (0.30699 bps)| NSE Circular NSE/FA/73061 | 2026-11-17 | 2026-03-01 | `VERIFIED_STATUTORY_MANDATE`| `https://nsearchives.nseindia.com/content/circulars/FA73061.pdf` |
| NSE IPFT Contribution | ₹0.01 per crore (0.00001 bps) | NSE Circular NSE/FA/73061 | 2026-11-17 | 2026-03-01 | `VERIFIED_STATUTORY_MANDATE`| `https://nsearchives.nseindia.com/content/circulars/FA73061.pdf` |
| SEBI Turnover Regulatory Fee | ₹10.00 per crore (0.01000 bps) | SEBI/LAD-NRO/GN/2021/13 | 2026-11-17 | 2021-06-01 | `VERIFIED_STATUTORY_MANDATE`| `https://www.sebi.gov.in` |
| Securities Transaction Tax (STT) | 0.10% buy, 0.10% sell | Finance (No. 2) Act, 2024 | 2026-11-17 | 2024-10-01 | `VERIFIED_STATUTORY_MANDATE`| `https://incometaxindia.gov.in` |
| Stamp Duty | 0.015% buy only | Indian Stamp Act, 1899 | 2026-11-17 | 2020-07-01 | `VERIFIED_STATUTORY_MANDATE`| `https://dor.gov.in` |
| Goods & Services Tax (GST) | 18% on Services Base | CGST / SGST Acts, 2017 | 2026-11-17 | 2017-07-01 | `VERIFIED_STATUTORY_MANDATE`| `https://cbic.gov.in` |
