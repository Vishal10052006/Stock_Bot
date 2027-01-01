# STOCK_BOT — P0 PORTFOLIO-LEVEL DP COST RECONCILIATION
## TWO-SCRIP PORTFOLIO MECHANICS, DEPOSITORY TARIFFS & EXECUTION BUFFER RECONCILIATION

**Authority:** Senior Quantitative Auditor and Trading-System Financial Controls Engineer  
**Audit Date:** Saturday, November 21, 2026 (System Local Time: `2026-11-21T07:48:00+05:30`)  
**Scope:** Forensic Verification of Depository Participant (DP) Charges on Multi-Scrip Delivery Portfolios  
**Accounting Standard:** Preserved 32.11 bps Historical Flat Rate; Immutable Settlement Ledgers  

---

### 1. Executive Summary & Problem Definition

In the previous forensic audit, the statutory delivery floor was calculated as **23.8175 bps** assuming **one** chargeable scrip ($₹15.93$). However, the standard evaluated candidate strategy (Top-2 equal weighting on $₹100,000$ capital) holds **two distinct stocks** ($₹50,000$ each).

This closure audit establishes:
1. **Demat Debit Tariff Structure:** CDSL/NSDL and Indian discount brokers levy DP charges **per ISIN (scrip) debited per trading day**, regardless of quantity or value sold.
2. **Two-Scrip Delivery Exit:** Exiting a 2-stock portfolio at the end of the 5-session holding period triggers **two distinct demat debits**:
   $$\text{DP Fee (2 Scrips)} = 2 \times (₹13.50 + 18\% \text{ GST}) = 2 \times ₹15.93 = \mathbf{₹31.86}$$
   Relative to tranche capital $C = ₹100,000$:
   $$\text{DP Cost Rate (2 Scrips)} = \frac{₹31.86}{₹100,000} \times 10,000 = \mathbf{3.1860\text{ bps}}$$
3. **Statutory Floor with 2 Scrips:** Adding $3.1860\text{ bps}$ DP charges to the other statutory non-execution components yields:
   $$\text{Statutory Floor (2 Scrips)} = \mathbf{25.4105\text{ bps}}$$
4. **Residual Execution Friction Buffer:**
   $$\Delta_{\text{buffer}} = 32.1100\text{ bps} - 25.4105\text{ bps} = \mathbf{+6.6995\text{ bps}} \approx \mathbf{6.70\text{ bps}}$$

---

### 2. Multi-Portfolio Statutory Cost Schedule

| Portfolio Structure | Number of Scrips Debited | Fixed DP Charge (₹) | DP Bps on $₹100,000$ | Statutory Non-DP Taxes (Bps) | Total Statutory Floor (Bps) | Historical Fixed Proxy (Bps) | Residual Execution Friction Buffer (Bps) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Top-2 Candidate (Standard)** | **2 Scrips** | **₹31.86** | **3.1860 bps** | 22.2245 bps | **25.4105 bps** | **32.1100 bps** | **+6.6995 bps** |
| **Top-1 Single Stock** | **1 Scrip** | **₹15.93** | **1.5930 bps** | 22.2245 bps | **23.8175 bps** | **32.1100 bps** | **+8.2925 bps** |
| **Defensive 100% Cash** | **0 Scrips** | **₹0.00** | **0.0000 bps** | 0.0000 bps | **0.0000 bps** | **0.0000 bps** | **0.0000 bps** |
| **Benchmark NIFTY 50 Index** | **0 Scrips (Index)** | **₹0.00** | **0.0000 bps** | 22.2245 bps | **22.2245 bps** | **32.1100 bps** | **+9.8855 bps** |
| **Universe Equal-Weight** | **10 Scrips** | **₹159.30** | **15.9300 bps** | 22.2245 bps | **38.1545 bps** | **32.1100 bps** | **-6.0445 bps** |

*Note on Universe Benchmark:* If the 10-stock equal-weight universe were executed as physical delivery, the 10 separate DP debit charges would total 38.15 bps. The historical 32.11 bps flat proxy gave the Universe benchmark a +6.04 bps advantage.

---

### 3. Rigorous Separation of Cost Taxonomy

To prevent recurring confusion between legal fees and simulation assumptions:
1. **Statutory Non-Execution Taxes & Levies:** Mandatory fees fixed by statutory law (STT 20.0 bps, Stamp Duty 1.5 bps, NSE 0.594 bps, SEBI 0.020 bps, GST 0.111 bps, DP ₹31.86 = 3.186 bps). These total **25.411 bps** for a 2-stock delivery trade.
2. **Historical Simulation Proxy:** The static flat rate of **32.11 bps** ($0.003211$) preserved across settled Blocks 1–4 to maintain immutable hash chains.
3. **Assumed Execution Friction Buffer:** The remaining **6.70 bps** ($32.11 - 25.411$) represents an uncalibrated top-down assumption covering opening auction crossing spreads and queue impact.
4. **Empirical Execution Friction:** Level 2 order book depth measurements. As documented, historical 5-minute OHLCV candles provide zero L2 depth. Dynamic empirical measurement is specified for Block 6+.

**Audit Verdict:** Preserved settled ledgers remain unaltered. The true statutory floor for the evaluated Top-2 portfolio is certified as **25.411 bps**, leaving an execution buffer of **6.70 bps**.
