# PHASE 5.2.26 — FINAL PORTFOLIO ACCOUNTING, TRANSACTION COST & BLOCK LINEAGE RECONCILIATION REPORT

**Audit Date:** November 17, 2026  
**Auditing Authority:** Senior Quantitative Portfolio Auditor and Financial Accounting Engineer  
**Governance Framework:** `OBSERVATION_ONLY` | `STOCK_BOT_LIVE_BROKER_ENABLED=false` | Immutable Cryptographic Artifacts | 40-Block Prospective Requirement  
**Repository Branch:** `feat/module1-paper-evidence-integrity`  

---

## 1. Executive Summary & Governance Locks

Phase 5.2.26 completes the final forensic accounting, transaction cost auditing, tranche cash reconciliation, and calendar lineage verification across Phases 5.2.21 through 5.2.25. 

### Governance Compliance
- **Trading Mode:** `OBSERVATION_ONLY` strictly maintained.
- **Broker Interface:** `STOCK_BOT_LIVE_BROKER_ENABLED=false` strictly locked; zero live orders submitted.
- **Capital Allocation:** ₹0.00 real money; 100% paper observation accounting.
- **Model Checksums:** All 5 frozen candidate model hashes verified unchanged:
  - Candidate 1 (Ridge Regression 5d): `dfeb3c90bf1e84ef8a06b3a10ef8db19b84774166d3176c9f3d656b104317538`
  - Candidate 2 (Logistic Directional 5d): `bed57843a7178de9251e9946aef5d55b7f294f04e660ee011897ef66281f33d3`
  - Candidate 3 (HistGBM 5d): `2206017170bf43e0c844d047d8a91130682cc2cfc7d002646c81b18f96bebe76`
  - Candidate 4 (Cross-Sectional Relative Strength): `5a35b7d5b9c1608bacd8613e1eab4bb7215369ce593852127229887a300b9bd3`
  - Candidate 5 (Downside Risk Calibrated Logistic): `7c94ef47c948050fa45650ca47d7e7ce9ccb340f35cb0f46d522ce7bcf1bbfac`
- **Promotion Gate:** Block 3 settled. Total settled independent non-overlapping blocks = **3 / 40 (7.5%)**. Model promotion is strictly blocked.

---

## 2. Next-Open Portfolio Return & Constituent Reconciliation

### 2.1 The Apparent Arithmetic Discrepancy
The reported constituent inputs for Candidate 1 (Ridge Top-2) under Next-Open primary execution were:
- **AXISBANK:** Entry ₹1,231.70 $\to$ Exit ₹1,336.40 $\implies R_{\text{AXIS}} = \frac{1336.40 - 1231.70}{1231.70} = \mathbf{+8.500447\%}$
- **SBIN:** Entry ₹975.10 $\to$ Exit ₹1,061.20 $\implies R_{\text{SBIN}} = \frac{1061.20 - 975.10}{975.10} = \mathbf{+8.829864\%}$

Taking the equal-weight continuous arithmetic mean yields:
$$\bar{R} = 0.5 \times (+8.500447\%) + 0.5 \times (+8.829864\%) = \mathbf{+8.665155\%}$$
However, the reported portfolio gross return was **+8.6641%** (a difference of $-0.001015\%$ or **$-0.1015\text{ bps}$**).

### 2.2 Independent Forensic Mathematical Proof
The $-0.1015\text{ bps}$ divergence is the exact mathematical consequence of **discrete integer share sizing** and the resulting **cash drag** against the ₹10,000,000.00 portfolio capital denominator:

1. **Allocated Capital per Asset:** $50\% \text{ of } ₹10,000,000.00 = ₹5,000,000.00$.
2. **AXISBANK Discrete Share Lot:**
   $$\text{Shares} = \left\lfloor \frac{5,000,000.00}{1,231.70} \right\rfloor = 4,059\text{ shares}$$
   - Invested Capital: $4,059 \times 1,231.70 = \mathbf{₹4,999,470.30}$
   - Uninvested Cash: $5,000,000.00 - 4,999,470.30 = \mathbf{₹529.70}$
   - Exit Value: $4,059 \times 1,336.40 = \mathbf{₹5,424,447.60}$
   - Gross P&L: $5,424,447.60 - 4,999,470.30 = \mathbf{+₹424,977.30}$
3. **SBIN Discrete Share Lot:**
   $$\text{Shares} = \left\lfloor \frac{5,000,000.00}{975.10} \right\rfloor = 5,127\text{ shares}$$
   - Invested Capital: $5,127 \times 975.10 = \mathbf{₹4,999,337.70}$
   - Uninvested Cash: $5,000,000.00 - 4,999,337.70 = \mathbf{₹662.30}$
   - Exit Value: $5,127 \times 1,061.20 = \mathbf{₹5,440,772.40}$
   - Gross P&L: $5,440,772.40 - 4,999,337.70 = \mathbf{+₹441,434.70}$
4. **Portfolio Capital & Cash Drag Reconciliation:**
   - Total Invested Capital: $4,999,470.30 + 4,999,337.70 = \mathbf{₹9,998,808.00}$
   - Total Idle Cash: $529.70 + 662.30 = \mathbf{₹1,192.00}$ ($0.01192\%$ of portfolio)
   - Total Portfolio Gross P&L: $424,977.30 + 441,434.70 = \mathbf{+₹866,412.00}$
   - **Return on Invested Capital:** $\frac{866,412.00}{9,998,808.00} = \mathbf{+8.665153\%}$ (matches unrounded continuous mean within 0.0002 bps).
   - **Return on Total Portfolio Starting Capital (Reported):**
     $$R_{\text{portfolio}} = \frac{866,412.00}{10,000,000.00} = \mathbf{+8.664120\%} \approx \mathbf{+8.6641\%}$$
   - **Exact Cash Drag:**
     $$\Delta = 8.665155\% - 8.664120\% = \mathbf{0.001035\%} = \mathbf{0.1035\text{ bps}}$$

The difference is completely explained by real-world discrete share sizing. The weights were not adjusted to force agreement; the portfolio return denominator is the total committed capital (₹10,000,000.00).

Detailed constituent calculations are preserved in [PHASE5_2_26_NEXT_OPEN_RETURN_RECONCILIATION.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_26_NEXT_OPEN_RETURN_RECONCILIATION.csv).

---

## 3. Transaction Cost Ledger Forensics

### 3.1 Resolving the 32.11 bps vs 33.41 bps Implied Cost Discrepancy
The statutory Indian equity delivery tariff model certified in Phase 5.2.20 specifies:
- **STT:** 0.10% on entry notional + 0.10% on exit notional (20.0 bps on turnover).
- **Stamp Duty:** 0.015% on entry notional only (1.5 bps on entry).
- **Exchange Charges:** 0.00345% on turnover + IPFT 0.0001% on turnover = 0.00355%.
- **SEBI Fee:** 0.0001% on turnover (₹10 per crore).
- **Brokerage:** ₹0.00 (Zero brokerage discount model).
- **DP Charges:** ₹13.50 flat per ISIN sell debit (CDSL ₹3.50 + Broker ₹10.00).
- **GST:** 18% on (Exchange + IPFT + SEBI + Brokerage + DP).
- **Slippage:** 4.85 bps on entry turnover + 4.85 bps on exit turnover = 9.70 bps on turnover.

When calculated against **static flat capital** (assuming exit notional equals entry notional, and ignoring flat DP debits), the theoretical round-trip rate is **32.1071 bps** ($\approx 32.11\text{ bps}$).

However, in an authentic trading execution:
1. **Turnover Appreciation:** The positions experienced an $+8.6641\%$ gain. Exit turnover ($₹10,865,220.00$) was substantially higher than entry turnover ($₹9,998,808.00$). Because STT, Exchange charges, SEBI fees, and Slippage are charged on **executed turnover**, higher exit proceeds incur higher nominal fees.
2. **Fixed Depository Charges:** DP charges are flat ₹13.50 + GST = ₹15.93 per stock debit, adding ₹31.86 total.

### 3.2 Statutory Component Breakdown (Next-Open vs Same-Close)

| Fee Component | Statutory Basis | Next-Open Ridge Top-2 (₹) | Next-Open Rate (bps) | Same-Close Ridge Top-2 (₹) | Same-Close Rate (bps) |
| :--- | :--- | :---: | :---: | :---: | :---: |
| **Brokerage** | Zero Brokerage Delivery | ₹0.00 | 0.0000 | ₹0.00 | 0.0000 |
| **STT** | 0.10% Buy + 0.10% Sell | ₹20,864.03 | 20.8640 | ₹20,888.33 | 20.8883 |
| **Stamp Duty** | 0.015% Buy Notional | ₹1,499.82 | 1.4998 | ₹1,499.93 | 1.4999 |
| **NSE & IPFT** | 0.00355% Turnover | ₹740.67 | 0.7407 | ₹741.54 | 0.7415 |
| **SEBI Turnover** | ₹10 per crore (0.0001%) | ₹20.86 | 0.0209 | ₹20.89 | 0.0209 |
| **DP Charges** | ₹13.50/ISIN debit | ₹27.00 | 0.0270 | ₹27.00 | 0.0270 |
| **GST** | 18% on Services & DP | ₹141.94 | 0.1419 | ₹142.10 | 0.1421 |
| **Slippage** | 4.85 bps Buy + 4.85 bps Sell | ₹10,119.05 | 10.1191 | ₹10,130.84 | 10.1308 |
| **Total Friction** | **Turnover-Reconstructed** | **₹33,413.38** | **33.4134** | **₹33,450.62** | **33.4506** |

### 3.3 Root Cause of the Phase 5.2.25 Markdown Report ₹32,110.40 Figure
In the narrative text of Phase 5.2.25 Section 4.2, the author printed ₹32,110.40 for Same-Close costs.
- **Root Cause:** The author naively multiplied the static flat rate by starting capital:
  $$₹10,000,000.00 \times 0.00321104 = \mathbf{₹32,110.40}$$
  This was an unverified narrative shortcut. The actual underlying ledger CSV (`PHASE5_2_25_TRANSACTION_COST_LEDGER.csv` and `PHASE5_2_25_BLOCK3_PORTFOLIO_RECONSTRUCTION.csv`) correctly computed and logged the turnover-based cost of **₹33,450.62**.

The full cost audit is preserved in [PHASE5_2_26_TRANSACTION_COST_RECONCILIATION.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_26_TRANSACTION_COST_RECONCILIATION.csv).

---

## 4. Five-Tranche Equity Correction & Operational Reality Audit

### 4.1 Finding the Exact ₹156.36 Discrepancy
In Phase 5.2.25, the summary report stated:
- Tranche 0: ₹2,293,197.48
- Tranches 1–4: ₹2,000,000.00 each ($\times 4 = ₹8,000,000.00$)
- Reported Total: ₹10,293,353.84
However:
$$₹2,293,197.48 + ₹8,000,000.00 = ₹10,293,197.48 \implies \mathbf{\Delta = ₹156.36}$$

**Forensic Discovery:** The ₹156.36 was NOT a calculation error in the portfolio total; it was the **exact net P&L of historical cohorts previously executed by Tranches 1 through 4** that the author omitted in the textual summary sentence:
- **Tranche 1 (Cohort 2 P&L):** $-₹4,595.24 \implies \text{Ending Equity: } \mathbf{₹1,995,404.76}$
- **Tranche 2 (Cohort 3 P&L):** $+₹6,263.35 \implies \text{Ending Equity: } \mathbf{₹2,006,263.35}$
- **Tranche 3 (Cohort 4 P&L):** $-₹3,441.80 \implies \text{Ending Equity: } \mathbf{₹1,996,558.20}$
- **Tranche 4 (Cohort 5 P&L):** $+₹1,930.05 \implies \text{Ending Equity: } \mathbf{₹2,001,930.05}$
- **Sum of Tranches 1–4 Net P&Ls:**
  $$-4,595.24 + 6,263.35 - 3,441.80 + 1,930.05 = \mathbf{+₹156.36}$$

Sum of all 5 tranches:
$$2,293,197.48 + 1,995,404.76 + 2,006,263.35 + 1,996,558.20 + 2,001,930.05 = \mathbf{₹10,293,353.84}$$
The reported total of ₹10,293,353.84 was exact to the paisa.

### 4.2 Operational Reality Audit: Is the Five-Tranche Simulation Continuous?
**CRITICAL AUDIT FINDING:**
During Block 3 (November 03 to November 11, 2026), the portfolio was **NOT an operational continuous five-tranche trading system**.
- **Tranche 0** was the **only active trading tranche**, executing Block 3 trades (SBIN and AXISBANK).
- **Tranches 1, 2, 3, and 4 held zero active positions** throughout Block 3. They remained in **100% idle cash**.

| Tranche ID | Cohort Lineage | Entry Date | Exit Date | Starting Equity (₹) | Block 3 Active Positions | Cash Balance (₹) | Gross P&L (₹) | Total Costs (₹) | Net P&L (₹) | Ending Equity (₹) | Tranche TWR % | Operational Status |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **TRANCHE_0** | Cohort 1 + 6 + Block 3 | 2026-10-19 | 2026-11-11 | ₹2,000,000.00 | SBIN & AXISBANK | ₹470.55 | ₹301,733.34 | ₹8,535.86 | +₹293,197.48 | ₹2,293,197.48 | +14.6599% | **ACTIVE_TRADING** |
| **TRANCHE_1** | Cohort 2 $\to$ Cash | 2026-10-21 | 2026-10-28 | ₹2,000,000.00 | **100% CASH** | ₹1,995,404.76 | -₹3,950.00 | ₹645.24 | -₹4,595.24 | ₹1,995,404.76 | -0.2298% | **IDLE_CASH** |
| **TRANCHE_2** | Cohort 3 $\to$ Cash | 2026-10-22 | 2026-10-29 | ₹2,000,000.00 | **100% CASH** | ₹2,006,263.35 | +₹6,920.00 | ₹656.65 | +₹6,263.35 | ₹2,006,263.35 | +0.3132% | **IDLE_CASH** |
| **TRANCHE_3** | Cohort 4 $\to$ Cash | 2026-10-23 | 2026-10-30 | ₹2,000,000.00 | **100% CASH** | ₹1,996,558.20 | -₹2,800.00 | ₹641.80 | -₹3,441.80 | ₹1,996,558.20 | -0.1721% | **IDLE_CASH** |
| **TRANCHE_4** | Cohort 5 $\to$ Cash | 2026-10-26 | 2026-11-02 | ₹2,000,000.00 | **100% CASH** | ₹2,001,930.05 | +₹2,580.00 | ₹649.95 | +₹1,930.05 | ₹2,001,930.05 | +0.0965% | **IDLE_CASH** |
| **PORTFOLIO** | **Bottom-Up Total** | **2026-10-19** | **2026-11-11** | **₹10,000,000.00** | **1 Active / 4 Cash** | **₹8,000,626.92** | **₹304,483.34** | **₹11,129.50** | **+₹293,353.84** | **₹10,293,353.84** | **+2.9335%** | **PARTIALLY_ACTIVE** |

The system must not be represented as an active continuous five-tranche trading system. During Block 3, it functioned as an 80% cash, 20% active single-tranche portfolio.

Full ledger is preserved in [PHASE5_2_26_TRANCHE_EQUITY_RECONCILIATION.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_26_TRANCHE_EQUITY_RECONCILIATION.csv).

---

## 5. Authoritative 40-Block Prospective Calendar

### 5.1 Reconciliation of Block Identifiers vs Cohort Identifiers
Across Phases 5.2.21 to 5.2.25, confusion arose between **daily overlapping cohorts** (Cohorts 1 through 5 launched on consecutive trading sessions) and **independent non-overlapping prospective blocks** (Blocks 1 through 40 spaced by 5 regular sessions):
- `BLOCK_01`: Signal 2026-10-19 close $\implies$ Sessions: Oct 21, 22, 23, 26, 27 $\implies$ Matured & Settled (`Cohort_1`).
- `BLOCK_02`: Signal 2026-10-27 close $\implies$ Sessions: Oct 28, 29, 30, Nov 02, 03 $\implies$ Matured & Settled (`Cohort_6`).
- `BLOCK_03`: Signal 2026-11-03 close $\implies$ Sessions: Nov 04, 05, 06, 09, 11 $\implies$ Matured & Settled (`Prospective_Cohort_3`).
- Overlapping daily cohorts (Cohort 2, 3, 4, 5) were non-independent intermediate cycles; they **must never be counted toward the 40 non-overlapping blocks**.

### 5.2 Authoritative 40-Block Master Register Summary
The authoritative register of all 40 non-overlapping blocks is published in [PHASE5_2_26_AUTHORITATIVE_BLOCK_CALENDAR.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_26_AUTHORITATIVE_BLOCK_CALENDAR.csv).

- **Blocks Settled:** 3 blocks (`BLOCK_01`, `BLOCK_02`, `BLOCK_03`).
- **Blocks Pending:** 37 blocks (`BLOCK_04` through `BLOCK_40`).
- **Block 4 Upcoming Horizon:** Signal: 2026-11-11 close $\implies$ Entry: 2026-11-12 open $\implies$ Sessions: Nov 12, 13, 16, 17, 18 $\implies$ Exit: 2026-11-18 close.

---

## 6. Performance Methodology Register

To eliminate ambiguity, all performance figures are categorized into isolated, non-mixed methodologies:

| Methodology Key | Evaluation Period | Calculation Basis | Gross Return | Friction (bps) | Net Return | Interpretation & Classification |
| :--- | :--- | :--- | :---: | :---: | :---: | :--- |
| **Next-Open Single-Block 3** | Nov 04 – Nov 11 | Gross P&L / Starting Capital | +8.6641% | 33.41 | **+8.3300%** | **Primary Executable Standard** on discrete integer shares. |
| **Next-Open + C5 Filter** | Nov 04 – Nov 11 | SBIN 100% Concentration | +8.8296% | 33.43 | **+8.4953%** | Concentrated alpha execution (SBIN outperformance). |
| **Same-Close Single-Block 3** | Nov 03 – Nov 11 | Theoretical Close-to-Close | +8.8927% | 33.45 | **+8.5582%** | Academic theoretical benchmark; upper reference bound. |
| **Sequential Compounded (Next-Open)** | Blocks 1, 2, 3 | $(1+R_1)(1+R_2)(1+R_3) - 1$ | +15.3950% | 97.63 | **+14.4187%** | Sequential 100% reinvestment across 3 matured blocks. |
| **Sequential Compounded (Same-Close)** | Blocks 1, 2, 3 | Theoretical Compounded | +15.6232% | 96.33 | **+14.6599%** | Reference compounded return; ending equity ₹11,465,992.35. |
| **Actual Realized Portfolio TWR** | Oct 19 – Nov 11 | Total Ending / Starting Equity | +3.0448% | 11.13 | **+2.9335%** | Realized portfolio return (1 active tranche + 4 cash tranches). |
| **Arithmetic Block Average** | Blocks 1, 2, 3 | $(R_1 + R_2 + R_3) / 3$ | +5.0301% | 32.11 | **+4.7090%** | Uncompounded statistical average; **not an investable TWR**. |
| **Equal-Weight Universe (Next-Open)** | Nov 04 – Nov 11 | 10-Stock Arithmetic Mean | +5.6507% | 33.05 | **+5.3296%** | Benchmark universe return under Next-Open execution. |
| **NIFTY 50 Index (Next-Open)** | Nov 04 – Nov 11 | Index Level Change | +6.3718% | 0.00 | **+6.3718%** | Broad market equity index benchmark. |
| **Random Top-2 (Next-Open)** | Nov 04 – Nov 11 | Random Equity Pair (BHARTI+LT)| +4.6391% | 32.79 | **+4.3180%** | Unskilled selection benchmark. |

Full benchmark comparisons are preserved in [PHASE5_2_26_BENCHMARK_COMPARISON.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_26_BENCHMARK_COMPARISON.csv) and [PHASE5_2_26_PORTFOLIO_PERFORMANCE_AUDIT.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_26_PORTFOLIO_PERFORMANCE_AUDIT.csv).

---

## 7. Compliance and Verification Register

| Deliverable Artifact | Description | Audit Status |
| :--- | :--- | :---: |
| [PHASE5_2_26_NEXT_OPEN_RETURN_RECONCILIATION.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_26_NEXT_OPEN_RETURN_RECONCILIATION.csv) | Constituent vs portfolio math, discrete share rounding, cash drag | **AUDITED & VERIFIED** |
| [PHASE5_2_26_TRANSACTION_COST_RECONCILIATION.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_26_TRANSACTION_COST_RECONCILIATION.csv) | Turnover statutory schedules, GST, DP, and flat-rate erratum resolution | **AUDITED & VERIFIED** |
| [PHASE5_2_26_TRANCHE_EQUITY_RECONCILIATION.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_26_TRANCHE_EQUITY_RECONCILIATION.csv) | Bottom-up tranche progression, ₹156.36 resolution, cash idle status | **AUDITED & VERIFIED** |
| [PHASE5_2_26_AUTHORITATIVE_BLOCK_CALENDAR.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_26_AUTHORITATIVE_BLOCK_CALENDAR.csv) | 40-block prospective schedule, session arrays, cohort lineage | **AUDITED & VERIFIED** |
| [PHASE5_2_26_PORTFOLIO_PERFORMANCE_AUDIT.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_26_PORTFOLIO_PERFORMANCE_AUDIT.csv) | Isolated performance methodologies without cross-contamination | **AUDITED & VERIFIED** |
| [PHASE5_2_26_BENCHMARK_COMPARISON.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_26_BENCHMARK_COMPARISON.csv) | Gross, net, cost, and alpha vs NIFTY, Universe, Random, and Cash | **AUDITED & VERIFIED** |
| [PHASE5_2_26_TEST_REPORT.md](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_26_TEST_REPORT.md) | Unit test suite and full ML regression suite logs | **AUDITED & VERIFIED** |
| [PHASE5_2_26_FINAL_DECISION.md](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_26_FINAL_DECISION.md) | Formal token, governance affirmation, gate status | **AUDITED & VERIFIED** |
