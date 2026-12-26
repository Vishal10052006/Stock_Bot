# STOCK_BOT — P0 HISTORICAL COST UNDERCOVERAGE AUDIT
## FORENSIC AUDIT OF 10-STOCK UNIVERSE UNDERCOVERAGE & NIFTY 50 PRICE INDEX ACCOUNTING

**Authority:** Senior Quantitative Auditor, Financial Controls Engineer, and Independent CTO Reviewer  
**Audit Date:** Saturday, November 21, 2026 (System Local Time: `2026-11-21T08:10:00+05:30`)  
**Scope:** Forensic Analysis of Discrepancies between Fixed 32.11 bps Proxy and Portfolio-Level Statutory Realities  
**Governance Standard:** Historical Ledgers Preserved; Accounting Defect Transparently Classified  

---

### 1. Executive Summary & Defect Classification

This audit formally resolves the financial accounting defect identified in earlier reports regarding benchmark cost treatment:
1. **The Universe Equal-Weight Undercoverage Defect:**
   - The Universe Equal-Weight benchmark holds all **10 pilot equities** ($₹10,000$ in each stock).
   - Exiting 10 physical delivery positions triggers **10 distinct demat debit events**.
   - Fixed DP charges alone total:
     $$10 \times (₹13.50 + 18\% \text{ GST}) = 10 \times ₹15.93 = \mathbf{₹159.30} \rightarrow \mathbf{15.9300\text{ bps}}$$
   - Non-DP statutory taxes (STT 20.0 bps, Stamp Duty 1.5 bps, NSE 0.594 bps, SEBI 0.020 bps, GST 0.111 bps) total **22.2245 bps**.
   - **True Statutory Non-Execution Delivery Floor:**
     $$22.2245\text{ bps} + 15.9300\text{ bps} = \mathbf{38.1545\text{ bps}}$$
   - **Historical Fixed Recorded Deduction:** **$32.1100\text{ bps}$** ($0.003211$).
   - **Undercoverage Deficit:**
     $$\Delta_{\text{undercoverage}} = 32.1100\text{ bps} - 38.1545\text{ bps} = \mathbf{-6.0445\text{ bps}}$$
   - **FORMAL AUDIT DIRECTIVE:** It is **prohibited** to describe this $-6.0445\text{ bps}$ negative residual as an "execution buffer". This condition is officially classified as:
     $$\mathbf{HISTORICAL\_COST\_UNDERCOVERAGE}$$
   - The historical simulation undercharged the Universe Equal-Weight benchmark by $6.0445\text{ bps}$ per block (a cumulative understatement of $\approx 24.18\text{ bps}$ across 4 blocks).

2. **The NIFTY 50 Index Proxy Accounting Reality:**
   - The NSE NIFTY 50 is a **Price Return Index (PRI)** compiled mathematically by NSE Indices Limited.
   - A price index does **NOT** pay STT, does **NOT** pay stamp duty, and does **NOT** debit shares from a demat account ($0\text{ DP charges}$).
   - The historical deduction of $32.11\text{ bps}$ from the NIFTY 50 index return (`nifty_net = nifty_gross - 0.003211`) was an **artificial simulation proxy**.
   - An investable implementation of NIFTY 50 would occur via an ETF (e.g. NIFTYBEES, where Total Expense Ratio is $\sim 0.04\%$ to $0.08\%$ annualized, or $\sim 0.07\text{ bps}$ per 5 sessions, plus 1 single DP debit of $1.593\text{ bps}$) or NIFTY Index Futures (F&O STT 0.02% to 0.10%, zero DP debits).
   - Pure price index actual statutory trading cost is **$0.0000\text{ bps}$**. The historical $32.11\text{ bps}$ deduction penalized the raw index by $+32.11\text{ bps}$.

---

### 2. Comprehensive Portfolio Cost Summary Across Blocks 1–4

| Portfolio Category | Chargeable Scrips | Allocated Capital ($C$) | Statutory Non-DP Taxes (Bps) | Fixed DP Debit Charges (Bps) | Total Statutory Cost (Bps) | Historical Flat Deduction (Bps) | Net Cost Residual (Bps) | Official Governance Classification |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| **Top-2 Candidate Portfolios (C1–C5)** | **2 Scrips** | $₹100,000$ | 22.2245 bps | 3.1860 bps ($2 \times ₹15.93$) | **25.4105 bps** | 32.1100 bps | **+6.6995 bps** | `ADEQUATE_STATUTORY_COVERAGE` (Execution Buffer) |
| **Filtered Strategy (Blocks 1–3)** | **2 Scrips** | $₹100,000$ | 22.2245 bps | 3.1860 bps ($2 \times ₹15.93$) | **25.4105 bps** | 32.1100 bps | **+6.6995 bps** | `ADEQUATE_STATUTORY_COVERAGE` (Execution Buffer) |
| **Filtered Strategy (Block 4 Cash)** | **0 Scrips** | $₹100,000$ (Cash)| 0.0000 bps | 0.0000 bps ($₹0.00$) | **0.0000 bps** | 0.0000 bps | **0.0000 bps** | `EXACT_ZERO_CASH_MATCH` |
| **Universe Equal-Weight Benchmark** | **10 Scrips** | $₹100,000$ | 22.2245 bps | 15.9300 bps ($10 \times ₹15.93$)| **38.1545 bps** | 32.1100 bps | **-6.0445 bps** | `HISTORICAL_COST_UNDERCOVERAGE` (Deficit) |
| **NIFTY 50 Index Benchmark** | **0 Scrips** | $₹100,000$ (Index)| 0.0000 bps | 0.0000 bps (Price Index) | **0.0000 bps** | 32.1100 bps | **+32.1100 bps** | `NON_TRADED_INDEX_SIMULATION_PROXY` |

---

### 3. Governance Ruling

1. **Settled Historical Records Remain Untouched:** Settled historical ledgers (`BLOCK_04_PREDICTION_OUTCOME_LEDGER.csv`, `PHASE5_2_21_OUTCOME_MATURITY_LEDGER.csv`) retain their $32.11\text{ bps}$ historical proxy to protect SHA-256 hash chains.
2. **Defect Formally Cataloged:** The $-6.0445\text{ bps}$ undercoverage for Universe Equal-Weight and the index proxy status of NIFTY 50 are permanently recorded in the financial controls registry.
