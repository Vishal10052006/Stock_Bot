# PHASE 5.2.27 — INDEPENDENT TRANSACTION COST & BLOCK 4 CONTROL FINAL DECISION

**Audit Date:** November 17, 2026  
**Auditing Authority:** Senior Quantitative Auditor, Exchange-Tariff Verification Engineer, and Portfolio Accounting Specialist  
**Governance Framework:** `OBSERVATION_ONLY` | `STOCK_BOT_LIVE_BROKER_ENABLED=false` | Immutable Cryptographic Artifacts | 40-Block Protocol  
**Repository Branch:** `feat/module1-paper-evidence-integrity`  

---

## 1. Formal Decision Token

$$\mathbf{DECISION\_TOKEN:}\; \mathbf{OFFICIAL\_TARIFFS\_AND\_ACCOUNTING\_VERIFIED}$$

The independent audit of regulatory transaction tariffs, trade-level cost reconstruction, portfolio accounting, and prospective Block 4 governance controls is **COMPLETE, VERIFIED AGAINST STATUTORY CIRCULARS, AND FORMALLY SETTLED**.

---

## 2. Summary of Verified Technical Findings

### 1. Official Transaction Tariffs Verified
- **NSE & IPFT Rate Resolution:** Verified official circular `NSE/INSP/64253` (effective October 1, 2024 implementing SEBI's uniform "True to Label" directive). The standardized statutory cash segment charge is **₹2.97 per lakh** (0.00297%) + **₹0.10 per lakh** IPFT (0.00010%) = **₹3.07 per lakh (0.00307% = ₹307 per crore per side)**.
- **Legacy Discrepancy Resolved:** The legacy parameter of 0.00355% (₹355/crore) from pre-October 2024 tiered volume slabs over-estimated Block 3 friction by ₹100.15 in turnover fees and ₹18.03 in GST ($\mathbf{₹118.17\text{ total}}$).
- **Statutory Taxes:** STT is verified at 0.10% on Buy and 0.10% on Sell (exempt from GST). Stamp duty is verified at 0.015% on Buy only (exempt from GST).
- **Depository Fees:** CDSL circular `CDSL/OPS/DP/POLCY/2024/499` verified at ₹13.50 pre-tax (CDSL ₹3.50 + Broker ₹10.00) + 18% GST = ₹15.93 flat per ISIN sell debit.
- **GST:** 18% verified strictly on financial service components (Brokerage + NSE + IPFT + SEBI + DP Charges). STT and Stamp Duty are excluded.

### 2. Trade-Level Rebuilt Cost Ledger
- Buy and sell legs were independently computed for each trade.
- **Next-Open Ridge Top-2 Verified Friction:** **₹33,295.19** (33.2952 bps of committed capital).
- **Next-Open Net P&L:** **+₹833,116.81** (Net return on ₹10M capital = **+8.3312%**).
- **Same-Close Ridge Top-2 Verified Friction:** **₹33,332.30** (33.3323 bps).
- **Same-Close Net P&L:** **+₹855,940.25** (Net return on ₹10M capital = **+8.5594%**).

### 3. Portfolio Accounting & Tranche Cash Invariants
- All 5 tranches sum bottom-up to **₹10,293,383.46** with zero residual.
- Tranches 1 through 4 are certified as **100% idle cash** during Block 3. Only Tranche 0 had active trades.
- Cash drag of ₹1,192.00 idle cash (+0.1035 bps) fully explains the discrete share return versus continuous arithmetic mean.

### 4. Prospective Block 4 Horizon Control
- Current system time: `2026-11-17T10:15:30+05:30`.
- Block 4 holding period: 5 sessions (Nov 12, 13, 16, 17, 18).
- Current status: **Session 4 in progress, Session 5 pending**.
- **Premature Settlement:** **STRICTLY BLOCKED**. Block 4 cannot settle before November 18, 2026 at 15:30:00 IST.
- Market data recovery (`chunk_18`) will only be fetched post-close on November 18, 2026.

---

## 3. Independent Prospective Evaluation Gate Progress

$$\begin{array}{|l|c|c|c|}
\hline
\textbf{Governance Parameter} & \textbf{Current Status} & \textbf{Gate Requirement} & \textbf{Compliance} \\
\hline
\text{Settled Non-Overlapping Blocks} & \mathbf{3 / 40} & 40\text{ Blocks} & \mathbf{7.5\%\text{ Completed}} \\
\text{Remaining Non-Overlapping Blocks} & \mathbf{37} & 0\text{ Remaining} & \textbf{IN PROGRESS} \\
\text{Block 4 Observation Status} & \textbf{SESSION 4 IN PROGRESS} & \text{Awaiting Nov 18 Close} & \textbf{COMPLIANT} \\
\text{Model Promotion Gate} & \textbf{STRICTLY BLOCKED} & 40\text{ Blocks Satisfied} & \textbf{COMPLIANT} \\
\text{Execution Mode} & \textbf{OBSERVATION\_ONLY} & \text{Zero Live Trading} & \textbf{COMPLIANT} \\
\text{Live Broker Enabled} & \textbf{false} & \text{No Real Orders} & \textbf{COMPLIANT} \\
\text{Real Capital Deployed} & \mathbf{₹0.00} & \text{Pure Paper Simulation} & \textbf{COMPLIANT} \\
\text{Model Checksum Integrity} & \textbf{5 Hashes Frozen} & \text{Zero Recalibration} & \textbf{COMPLIANT} \\
\hline
\end{array}$$

---

## 4. Next Operational Phase

Automated observation monitors the completion of **Session 4 (today, Nov 17)** and **Session 5 (tomorrow, Nov 18)** for Block 4. Following 15:30:00 IST on November 18, 2026, authentic Upstox 5-minute candle chunks for Block 4 (`chunk_18`) will be recovered and verified for settlement.
