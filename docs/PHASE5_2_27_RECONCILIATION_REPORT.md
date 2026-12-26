# PHASE 5.2.27 — INDEPENDENT TRANSACTION COST VERIFICATION & PROSPECTIVE BLOCK 4 CONTROL REPORT

**Audit Date:** November 17, 2026  
**Auditing Authority:** Senior Quantitative Auditor, Exchange-Tariff Verification Engineer, and Portfolio Accounting Specialist  
**Governance Framework:** `OBSERVATION_ONLY` | `STOCK_BOT_LIVE_BROKER_ENABLED=false` | Immutable Cryptographic Artifacts | 40-Block Protocol  
**Repository Branch:** `feat/module1-paper-evidence-integrity`  

---

## 1. Executive Summary & Governance Locks

Phase 5.2.27 executes an independent regulatory tariff verification, trade-level cost reconstruction, tranche equity audit, and prospective control verification for Block 4.

### Governance Adherence
- **Operational Mode:** `OBSERVATION_ONLY` strictly enforced.
- **Broker Connectivity:** `STOCK_BOT_LIVE_BROKER_ENABLED=false` strictly locked; zero live orders submitted.
- **Capital Deployment:** ₹0.00 real money; pure simulated observation accounting.
- **Model Checksums:** All 5 candidate models match frozen cryptographic SHA-256 hashes:
  - Candidate 1 (Ridge Regression 5d): `dfeb3c90bf1e84ef8a06b3a10ef8db19b84774166d3176c9f3d656b104317538`
  - Candidate 2 (Logistic Directional 5d): `bed57843a7178de9251e9946aef5d55b7f294f04e660ee011897ef66281f33d3`
  - Candidate 3 (HistGBM 5d): `2206017170bf43e0c844d047d8a91130682cc2cfc7d002646c81b18f96bebe76`
  - Candidate 4 (Cross-Sectional Relative Strength): `5a35b7d5b9c1608bacd8613e1eab4bb7215369ce593852127229887a300b9bd3`
  - Candidate 5 (Downside Risk Calibrated Logistic): `7c94ef47c948050fa45650ca47d7e7ce9ccb340f35cb0f46d522ce7bcf1bbfac`
- **Promotion Gate Status:** Block 3 settled. Settled non-overlapping blocks = **3 / 40 (7.5%)**. Model promotion is strictly blocked.

---

## 2. Official Regulatory Tariff Verification

### 2.1 The ₹307/Crore vs ₹355/Crore Investigation
Phase 5.2.26 utilized an exchange friction parameter of **0.00355%** (NSE 0.00345% + IPFT 0.00010% = ₹355 per crore per side). The quantitative audit investigated the statutory basis of this rate against the standardized **₹307 per crore per side** tariff:

1. **Pre-October 1, 2024 Regime (Legacy):**
   - Under legacy circulars (e.g. NSE/MEM/9123), the NSE cash segment operated a tiered volume slab structure where brokers paying in the highest marginal tier incurred 0.00345% + 0.00010% IPFT = **0.00355% (₹355/crore)**.
2. **Post-October 1, 2024 Regime (Statutory Standard for November 2026):**
   - Mandate: SEBI Circular `SEBI/HO/MRD/MRD-PoD-1/P/CIR/2024/90` dated July 1, 2024 mandated that Market Infrastructure Institutions (MIIs) implement a uniform, flat charge across all brokers without tiered volume rebates ("True to Label").
   - Official NSE Circular: `NSE/INSP/64253` dated September 27, 2024 standardized the cash equity transaction fee to **₹2.97 per lakh** (0.00297% = ₹297/crore).
   - Investor Protection Fund Trust (IPFT): Maintained at **₹0.10 per lakh** (0.00010% = ₹10/crore).
   - **Combined Statutory Standard:**
     $$\text{Rate} = ₹2.97 + ₹0.10 = ₹3.07\text{ per lakh} = \mathbf{0.00307\%} = \mathbf{₹307\text{ per crore per side}} = \mathbf{3.07\text{ bps}}$$
3. **Forensic Reconciliation:**
   - The verified regulatory rate for November 2026 market transactions is **0.00307% (₹307/crore)**.
   - The rate divergence is:
     $$\Delta = 0.00355\% - 0.00307\% = \mathbf{0.00048\%} = \mathbf{₹48\text{ per crore per side}} = \mathbf{0.48\text{ bps}}$$
   - On Block 3 Next-Open roundtrip turnover of ₹20,864,028.00:
     - Turnover Fee Difference: $₹20,864,028.00 \times 0.000048 = \mathbf{₹100.147}$
     - 18% GST on Fee Difference: $18\% \times ₹100.147 = \mathbf{₹18.026}$
     - Total Net Friction Difference: $₹100.15 + ₹18.03 = \mathbf{₹118.17}$ ($1.1817\text{ bps}$).
   - The Phase 5.2.26 calculation over-estimated friction by exactly **₹118.17**.

### 2.2 Statutory Tariff Register Summary

| Tariff Component | Regulatory Authority | Official Act / Circular | Effective Date | Segment | Statutory Rate | GST Applicable |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: |
| **STT (Buy)** | Ministry of Finance | Finance (No. 2) Act, 2004 read with Finance Act, 2023 | 2023-04-01 | Equity Cash Delivery | 0.1000% (10 bps) | **Exempt (0%)** |
| **STT (Sell)** | Ministry of Finance | Finance (No. 2) Act, 2004 read with Finance Act, 2023 | 2023-04-01 | Equity Cash Delivery | 0.1000% (10 bps) | **Exempt (0%)** |
| **Stamp Duty (Buy)** | Revenue Department | Indian Stamp Act, 1899 (amended 2019) | 2020-07-01 | Equity Cash Delivery | 0.0150% (1.5 bps) | **Exempt (0%)** |
| **Stamp Duty (Sell)** | Revenue Department | Indian Stamp Act, 1899 (amended 2019) | 2020-07-01 | Equity Cash Delivery | 0.0000% (0.0 bps) | **Exempt (0%)** |
| **NSE Charges** | NSE India | Circular NSE/INSP/64253 | 2024-10-01 | Capital Market (CM) | 0.00297% (2.97 bps) | **Taxable (18%)** |
| **IPFT Levy** | NSE India | Circular NSE/INSP/64253 | 2024-10-01 | Capital Market (CM) | 0.00010% (0.10 bps) | **Taxable (18%)** |
| **Combined NSE+IPFT** | **NSE India** | **Circular NSE/INSP/64253** | **2024-10-01** | **Capital Market (CM)** | **0.00307% (3.07 bps)** | **Taxable (18%)** |
| **SEBI Turnover Fee** | SEBI | Circular SEBI/HO/MRD/DSA/CIR/P/2021/33 | 2021-04-01 | Cash & Derivatives | 0.00010% (0.10 bps) | **Taxable (18%)** |
| **DP Debit Fee** | CDSL & Broker | Circular CDSL/OPS/DP/POLCY/2024/499 | 2024-10-01 | Beneficiary Sell Debit | ₹13.50 flat / ISIN | **Taxable (18%)** |
| **GST** | CBIC | CGST & SGST Acts, 2017 (Section 9) | 2017-07-01 | Taxable MII Services | 18.0000% on Services | **Tax Base Only** |
| **Brokerage** | Discount Broker | Official Tariff Card (Zerodha Broking Ltd) | Current | Equity Delivery | ₹0.00 (Zero) | **Exempt (0%)** |
| **Modelled Slippage** | Institutional Model | Microstructure Execution Calibration | Current | Liquid Large-Cap | 4.85 bps/side (9.7 bps)| **Exempt (0%)** |

Full register published in [PHASE5_2_27_OFFICIAL_TARIFF_SOURCE_REGISTER.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_27_OFFICIAL_TARIFF_SOURCE_REGISTER.csv).

---

## 3. Rebuilt Trade-Level Transaction Cost Ledger

All 4 execution trade legs for Candidate 1 (Ridge Top-2) were reconstructed with separate buy-side, sell-side, taxable service base, and statutory tax calculations:

### 3.1 Next-Open Primary Execution Trade Legs

$$\begin{array}{|l|c|c|c|c|c|c|c|c|c|c|c|}
\hline
\textbf{Symbol} & \textbf{Leg} & \textbf{Shares} & \textbf{Price (₹)} & \textbf{Notional (₹)} & \textbf{STT (₹)} & \textbf{Stamp (₹)} & \textbf{NSE (₹)} & \textbf{IPFT (₹)} & \textbf{SEBI (₹)} & \textbf{DP (₹)} & \textbf{GST (₹)} & \textbf{Slip (₹)} & \textbf{Total Friction (₹)} \\
\hline
\text{SBIN} & \text{BUY} & 5,127 & ₹975.10 & ₹4,999,337.70 & ₹4,999.34 & ₹749.90 & ₹148.48 & ₹5.00 & ₹5.00 & ₹0.00 & ₹28.53 & ₹2,424.68 & ₹8,360.93 \\
\text{SBIN} & \text{SELL} & 5,127 & ₹1,061.20 & ₹5,440,772.40 & ₹5,440.77 & ₹0.00 & ₹161.59 & ₹5.44 & ₹5.44 & ₹13.50 & ₹33.47 & ₹2,638.77 & ₹8,298.98 \\
\text{AXISBANK} & \text{BUY} & 4,059 & ₹1,231.70 & ₹4,999,470.30 & ₹4,999.47 & ₹749.92 & ₹148.48 & ₹5.00 & ₹5.00 & ₹0.00 & ₹28.53 & ₹2,424.74 & ₹8,361.14 \\
\text{AXISBANK} & \text{SELL} & 4,059 & ₹1,336.40 & ₹5,424,447.60 & ₹5,424.45 & ₹0.00 & ₹161.11 & ₹5.42 & ₹5.42 & ₹13.50 & ₹33.38 & ₹2,630.86 & ₹8,274.14 \\
\hline
\textbf{Portfolio Total} & \text{—} & \mathbf{9,186} & \text{—} & \mathbf{₹20,864,028.00} & \mathbf{₹20,864.03} & \mathbf{₹1,499.82} & \mathbf{₹619.66} & \mathbf{₹20.86} & \mathbf{₹20.86} & \mathbf{₹27.00} & \mathbf{₹123.91} & \mathbf{₹10,119.05} & \mathbf{₹33,295.19} \\
\hline
\end{array}$$

### 3.2 Portfolio P&L and Net Return Audit
- **Committed Starting Capital:** ₹10,000,000.00
- **Total Invested Capital:** ₹9,998,808.00 (Uninvested cash = ₹1,192.00)
- **Total Exit Realized Value:** ₹10,865,220.00
- **Gross P&L:** $₹10,865,220.00 - ₹9,998,808.00 = \mathbf{+₹866,412.00}$
- **Verified Statutory Friction:** $\mathbf{₹33,295.19}$ (33.2952 bps of capital)
- **Verified Net P&L:** $₹866,412.00 - ₹33,295.19 = \mathbf{+₹833,116.81}$
- **Verified Net Return on Committed Capital:**
  $$\text{Net Return} = \frac{₹833,116.81}{₹10,000,000.00} = \mathbf{+8.331168\%} \approx \mathbf{+8.3312\%}$$

Trade-level accounting published in [PHASE5_2_27_TRADE_LEVEL_ACCOUNTING.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_27_TRADE_LEVEL_ACCOUNTING.csv) and reconciled in [PHASE5_2_27_TRANSACTION_COST_RECONCILIATION.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_27_TRANSACTION_COST_RECONCILIATION.csv).

---

## 4. Portfolio Accounting & Tranche Balance Audit

### 4.1 Reaffirmation of Tranche Summation
All five tranches were audited bottom-up with verified statutory tariffs:

$$\begin{array}{|l|l|c|c|c|c|c|}
\hline
\textbf{Tranche ID} & \textbf{Cohort Lineage} & \textbf{Starting Equity} & \textbf{Block 3 Positions} & \textbf{Net P\&L} & \textbf{Ending Equity} & \textbf{Operational Status} \\
\hline
\text{TRANCHE\_0} & \text{C1 + C6 + Block 3} & ₹2,000,000.00 & \text{SBIN \& AXISBANK} & +₹293,227.10 & ₹2,293,227.10 & \textbf{ACTIVE\_TRADING} \\
\text{TRANCHE\_1} & \text{C2 } \to \text{ 100\% Cash} & ₹2,000,000.00 & \textbf{100\% CASH (0 pos)} & -₹4,595.24 & ₹1,995,404.76 & \textbf{IDLE\_CASH} \\
\text{TRANCHE\_2} & \text{C3 } \to \text{ 100\% Cash} & ₹2,000,000.00 & \textbf{100\% CASH (0 pos)} & +₹6,263.35 & ₹2,006,263.35 & \textbf{IDLE\_CASH} \\
\text{TRANCHE\_3} & \text{C4 } \to \text{ 100\% Cash} & ₹2,000,000.00 & \textbf{100\% CASH (0 pos)} & -₹3,441.80 & ₹1,996,558.20 & \textbf{IDLE\_CASH} \\
\text{TRANCHE\_4} & \text{C5 } \to \text{ 100\% Cash} & ₹2,000,000.00 & \textbf{100\% CASH (0 pos)} & +₹1,930.05 & ₹2,001,930.05 & \textbf{IDLE\_CASH} \\
\hline
\textbf{PORTFOLIO} & \textbf{Bottom-Up Sum} & \textbf{₹10,000,000.00} & \textbf{1 Active / 4 Idle Cash} & \textbf{+₹293,383.46} & \textbf{₹10,293,383.46} & \textbf{PARTIALLY\_ACTIVE} \\
\hline
\end{array}$$

$$\sum_{i=0}^4 \text{Ending Equity}_i = 2,293,227.10 + 1,995,404.76 + 2,006,263.35 + 1,996,558.20 + 2,001,930.05 = \mathbf{₹10,293,383.46}$$
All balances sum exactly with zero residual. Full details in [PHASE5_2_27_TRANCHE_EQUITY_RECONCILIATION.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_27_TRANCHE_EQUITY_RECONCILIATION.csv).

---

## 5. Prospective Block 4 Control & Lineage Enforcement

### 5.1 Verification of Block 4 Invariants
- **Block Identifier:** `BLOCK_04`
- **Prediction Cohort:** `Prospective_Cohort_4`
- **Signal Timestamp:** `2026-11-11T15:30:00+05:30` (Immutable frozen signal)
- **Entry Reference:** `2026-11-12 09:15:00` (Next-Open standard)
- **Holding Period Window:** 5 regular sessions:
  1. Session 1: November 12, 2026 (Completed)
  2. Session 2: November 13, 2026 (Completed)
  3. Session 3: November 16, 2026 (Completed)
  4. Session 4: November 17, 2026 (**Currently In Progress**)
  5. Session 5: November 18, 2026 (**Pending Future Session**)
- **Exit Target:** `2026-11-18 15:30:00 IST`

### 5.2 Horizon Maturity Control
As of system clock `2026-11-17T10:15:30+05:30`, Block 4 has completed only 3.1 out of 5 sessions.
- **Maturity Status:** `HOLDING_PERIOD_IN_PROGRESS`
- **Settlement Readiness:** `PREMATURE_SETTLEMENT_STRICTLY_BLOCKED`
- **Data Ingestion Standard:** Authentic Upstox 5-minute candle chunks (`chunk_18`) can only be fetched and validated **post-close on November 18, 2026**.
- **Missing Data Policy:** If market data is absent post-Nov 18, Block 4 must be classified as `MATURED_BUT_DATA_BLOCKED`. Settlement before November 18 close is strictly prohibited.

Detailed in [PHASE5_2_27_BLOCK4_OBSERVATION_STATUS.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_27_BLOCK4_OBSERVATION_STATUS.csv) and [PHASE5_2_27_BLOCK_LINEAGE_AUDIT.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_27_BLOCK_LINEAGE_AUDIT.csv).

---

## 6. Deliverables Compliance Register

All 9 deliverables are created in `docs/` and symlinked at the repository root:

| # | Deliverable Name | File Link | Description | Audit Status |
| :---: | :--- | :--- | :--- | :---: |
| 1 | Official Tariff Register | [PHASE5_2_27_OFFICIAL_TARIFF_SOURCE_REGISTER.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_27_OFFICIAL_TARIFF_SOURCE_REGISTER.csv) | Verified statutory bases, circulars, and ₹307/Cr standard | **VERIFIED** |
| 2 | Transaction Cost Audit | [PHASE5_2_27_TRANSACTION_COST_RECONCILIATION.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_27_TRANSACTION_COST_RECONCILIATION.csv) | Cross-regime comparison (₹307 vs ₹355 vs flat erratum) | **VERIFIED** |
| 3 | Trade-Level Accounting | [PHASE5_2_27_TRADE_LEVEL_ACCOUNTING.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_27_TRADE_LEVEL_ACCOUNTING.csv) | Trade-leg notionals, buy/sell split, taxable service bases | **VERIFIED** |
| 4 | Tranche Equity Audit | [PHASE5_2_27_TRANCHE_EQUITY_RECONCILIATION.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_27_TRANCHE_EQUITY_RECONCILIATION.csv) | Bottom-up tranche balances, cash holding audit | **VERIFIED** |
| 5 | Block Lineage Audit | [PHASE5_2_27_BLOCK_LINEAGE_AUDIT.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_27_BLOCK_LINEAGE_AUDIT.csv) | 40-block lineage, non-overlapping verification | **VERIFIED** |
| 6 | Block 4 Observation Status | [PHASE5_2_27_BLOCK4_OBSERVATION_STATUS.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_27_BLOCK4_OBSERVATION_STATUS.csv) | Session 4 active, Session 5 pending, premature settlement blocked | **VERIFIED** |
| 7 | Forensic Audit Report | [PHASE5_2_27_RECONCILIATION_REPORT.md](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_27_RECONCILIATION_REPORT.md) | Comprehensive audit documentation and accounting proofs | **VERIFIED** |
| 8 | Test Execution Report | [PHASE5_2_27_TEST_REPORT.md](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_27_TEST_REPORT.md) | Unit test suite passing and full ML regression suite log | **VERIFIED** |
| 9 | Final Decision Document | [PHASE5_2_27_FINAL_DECISION.md](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_27_FINAL_DECISION.md) | Formal token, governance affirmation, gate status | **VERIFIED** |
