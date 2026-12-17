# STOCK_BOT — P0 STATUTORY AND BROKER EVIDENCE REGISTER
## LEGAL SOURCES, OFFICIAL NOTIFICATIONS, DIRECTORY PATHS & VERIFICATION STATUS

**Authority:** Senior Quantitative Auditor, Financial Controls Engineer, and Independent CTO Reviewer  
**Audit Date:** Saturday, November 21, 2026 (System Local Time: `2026-11-21T08:10:00+05:30`)  
**Scope:** Primary Source Verification for All Transaction Costs, Regulatory Levies & Depository Tariffs  

---

### 1. Evidence Verification Schedule

| Fee Component | Statutory or Commercial Category | Primary Legal / Regulatory Source | Official Circular / Gazette / Act Reference | Issuing Authority | Applicable Rate Formula | Calculation on $C = ₹100k$ | Verification Status | Official Source URL / Provenance |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :---: | :--- |
| **Securities Transaction Tax (STT)**| Universal Statutory Mandate | Finance (No. 2) Act, 2004; Section 98, Chapter VII | Act No. 23 of 2004; amended by Finance Act, 2023 & 2024 | Ministry of Finance (CBDT), Govt of India | 0.10% Buy + 0.10% Sell on Delivery Turnover | $₹100 + ₹100 = ₹200.00$ (**20.0000 bps**) | `VERIFIED_STATUTORY_LAW` | https://incometaxindia.gov.in/Acts/Finance%20Acts/2004/102120000000037887.htm |
| **Stamp Duty** | Universal Statutory Mandate | Indian Stamp Act, 1899; Section 9A | Part 1, Chapter IV, Finance Act, 2019 (Act 7 of 2019); MOF Notification S.O. 122(E) | Department of Revenue, Ministry of Finance | 0.015% on Purchase Value (Buyer Only) | $0.00015 \times 100,000 = ₹15.00$ (**1.5000 bps**) | `VERIFIED_STATUTORY_LAW` | https://egazette.gov.in/WriteReadData/2020/215160.pdf |
| **NSE Transaction Charges** | Exchange Tariff | National Stock Exchange Rules & Circulars | Circular Ref No: NSE/F&A/64239 ("Revision in Transaction Charges for Cash Segment") | National Stock Exchange of India Ltd (NSE) | 0.00297% on Traded Value on Round-Trip ($2C = ₹200,000$) | $0.0000297 \times 200,000 = ₹5.94$ (**0.5940 bps**) | `VERIFIED_EXCHANGE_TARIFF` | https://nsearchives.nseindia.com/content/circulars/FA64239.pdf |
| **SEBI Regulatory Fee** | Regulatory Levy | SEBI (Payment of Fees) (Amendment) Regulations, 2021 | Gazette Notification SEBI/LAD-NRO/GN/2021/13 | Securities and Exchange Board of India (SEBI) | ₹10 per Crore of Traded Turnover on Round-Trip ($2C$) | $200,000 \times 10 / 10,000,000 = ₹0.20$ (**0.0200 bps**) | `VERIFIED_REGULATORY_TARIFF` | https://www.sebi.gov.in/legal/regulations/mar-2021/sebi-payment-of-fees-amendment-regulations-2021_49603.html |
| **DP Debit Fee (CDSL Share)**| Depository Tariff | CDSL Schedule of Charges for Depository Participants | CDSL Communique CDSL/OPS/DP/POLCY/2024/225 | Central Depository Services (India) Limited | ₹5.50 per debit instruction per ISIN | ₹5.50 per scrip debited on sell leg | `VERIFIED_DEPOSITORY_TARIFF` | https://www.cdslindia.com/downloads/publications/Tariff%20Structure.pdf |
| **DP Debit Fee (Broker Markup)**| Broker Commercial Tariff | Upstox Schedule of Charges / Zerodha Tariff Sheet | Published Commercial Schedule of Charges (Equity Delivery) | RKSV Securities India Pvt. Ltd. (Upstox) | ₹8.00 broker markup + 18% GST (₹2.43) $\rightarrow$ ₹15.93 total | $2 \times ₹15.93 = ₹31.86$ (**3.1860 bps** on 2 scrips) | `BROKER_COMMERCIAL_TERMS` | https://upstox.com/pricing/ |
| **Goods & Services Tax (GST)**| Universal Statutory Mandate | Central GST Act, 2017 (Act 12 of 2017), Section 9 | Notification No. 11/2017-Central Tax (Rate); SAC Code: 997152 | Goods and Services Tax Council / CBIC | 18% on Taxable Services (NSE + SEBI charges) | $18\% \times (₹5.94 + ₹0.20) = ₹1.1052$ (**0.1105 bps**) | `VERIFIED_STATUTORY_LAW` | https://cbic-gst.gov.in/gst-goods-services-rates.html |
| **Execution Spread & Slippage**| Simulation Assumption | Phase 5.2.21 Configuration Lineage | `scripts/build_block4_outcome_processing.py:58` | Internal Research Simulation Lineage | Residual buffer under 32.11 bps historical proxy | Residual of $32.11 - 25.41 = 6.70\text{ bps}$ ($₹66.99$) | `UNVERIFIED_EXECUTION_ASSUMPTION` | Internal Codebase Lineage (`TRANSACTION_FRICTION_RATE = 0.003211`) |

---

### 2. Separation of Universal Statutory Mandates vs Broker Pricing

1. **Universal Statutory Charges:** STT (20.0 bps), Stamp Duty (1.5 bps), NSE (0.594 bps), SEBI (0.020 bps), GST (0.111 bps). These apply equally across every Indian broker and clearing member.
2. **Broker-Specific Pricing:** DP charges (₹15.93 per scrip) and brokerage (₹0 on delivery for discount brokers vs ₹20 for full-service).
3. **Execution Modeling Assumptions:** Spread and slippage. Explicitly labeled `UNVERIFIED_EXECUTION_ASSUMPTION` because historical 5-minute bars lack order book depth.
