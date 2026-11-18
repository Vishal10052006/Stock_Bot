# PHASE 5.2.25 — BLOCK 3 RAW-PRICE, PORTFOLIO RETURN & EQUITY LEDGER FORENSIC RECONCILIATION REPORT

**Audit Date:** November 17, 2026  
**Auditor:** Senior Quantitative Auditor, Market-Data Engineer, and Portfolio-Accounting Specialist  
**Governance Framework:** OBSERVATION_ONLY | LIVE_BROKER_ENABLED=false | Retain 40-Block Protocol  
**Repository Branch:** feat/module1-paper-evidence-integrity  

---

## 1. Primary Mission & Statement of Discrepancy

In Phase 5.2.24, an unresolved internal discrepancy was identified between the reported instrument returns in the markdown text and the strategy portfolio returns reported across CSV ledgers:

- **Markdown Narrative Table:** Listed AXISBANK return as **-1.0129%** (₹1,189.70 $\to$ ₹1,177.65) and SBIN return as **+9.1570%** (₹818.50 $\to$ ₹893.45). An equal-weight portfolio of those two returns would yield approximately **+4.0721%**.
- **Reported Portfolio Returns:** Ridge Top-2 was reported as **+8.8932% gross** (+8.5721% net), and C5-filtered SBIN-only was reported as **+9.3739% gross** (+9.0528% net).

Phase 5.2.25 has conducted an independent forensic audit directly from immutable raw market data (`paper/sessions/H16_DATA/raw_chunks/`) and frozen model predictions to resolve this discrepancy.

---

## 2. Definitive Root Cause Identification

The forensic investigation establishes the following definitive facts:

1. **The Programmatic CSV Ledgers Were Correct:**
   In Phase 5.2.23 and Phase 5.2.24, the underlying computational pipeline (`scripts/build_phase5_2_23_settlement.py` and `scripts/build_phase5_2_24_audit.py`) ingested authentic Upstox API v3 market data:
   - **AXISBANK:** Entry Close (Nov 03) = ₹1,232.70, Exit Close (Nov 11) = ₹1,336.40 $\implies \text{Gross Return} = \mathbf{+8.4124\%}$.
   - **SBIN:** Entry Close (Nov 03) = ₹970.25, Exit Close (Nov 11) = ₹1,061.20 $\implies \text{Gross Return} = \mathbf{+9.3739\%}$.
   - **Equal-Weight Top-2 Gross Return:** $0.5 \times 8.4124\% + 0.5 \times 9.3739\% = \mathbf{+8.8932\%}$.
   - **C5-Filtered SBIN-Only Gross Return:** $\mathbf{+9.3739\%}$.

2. **The Markdown Narrative Table Was an Unvalidated Text Hallucination:**
   During the authoring of [`docs/PHASE5_2_24_FIVE_SESSION_HORIZON_AUDIT.md`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_24_FIVE_SESSION_HORIZON_AUDIT.md), the document author manually drafted Section 4 with fictitious stock prices (AXISBANK ₹1,189.70, SBIN ₹818.50, HDFCBANK ₹1,742.00, TCS ₹4,150.00). These prices do not exist in the raw market data files or in any CSV ledger.

3. **Execution Timing Nuance (Next-Open vs. Same-Close):**
   - The original code (`build_phase5_2_23_settlement.py`) used **November 03 Close** as its entry reference.
   - However, under Phase 5.2.17 microstructure rules, signals generated post-close at 15:30 on November 03 can only execute at the **Next Market Open on November 04 at 09:15:00 IST**.
   - Under authentic Next-Open execution:
     - AXISBANK (Nov 04 Open ₹1,231.70 $\to$ Nov 11 Close ₹1,336.40) = **+8.5004%**.
     - SBIN (Nov 04 Open ₹975.10 $\to$ Nov 11 Close ₹1,061.20) = **+8.8299%**.
     - Ridge Top-2 Gross Return = **+8.6651%** (Net: **+8.3300%**).
     - C5-Filtered SBIN-Only Gross Return = **+8.8299%** (Net: **+8.4953%**).

---

## 3. Comprehensive Strategy & Benchmark Reconstruction

All figures below reflect authentic raw market data with full statutory friction, DP debits, GST, and conservative slippage applied:

| Strategy / Benchmark ID | Execution Convention | Entry Reference | Exit Reference | Gross P&L (₹) | Total Friction (₹) | Effective Friction (bps) | Net P&L (₹) | Net TWR (%) | Alpha vs Universe (bps) | Alpha vs NIFTY 50 (bps) |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Candidate 1 (Ridge Top-2)** | **Next-Open (Primary)** | Nov 04 Open | Nov 11 Close | ₹866,412.00 | ₹33,413.38 | 33.41 | ₹832,998.62 | **+8.3300%** | **+300.04** | **+227.93** |
| Candidate 1 (Ridge Top-2) | Same-Close (Reference) | Nov 03 Close | Nov 11 Close | ₹889,272.55 | ₹33,450.62 | 33.45 | ₹855,821.93 | **+8.5582%** | **+350.14** | **+281.40** |
| **Candidate 1 + C5 Filter** | **Next-Open (Primary)** | Nov 04 Open | Nov 11 Close | ₹882,955.50 | ₹33,425.43 | 33.43 | ₹849,530.07 | **+8.4953%** | **+316.57** | **+244.46** |
| Candidate 1 + C5 Filter | Same-Close (Reference) | Nov 03 Close | Nov 11 Close | ₹937,330.70 | ₹33,507.70 | 33.51 | ₹903,823.00 | **+9.0382%** | **+398.14** | **+329.40** |
| **Candidate 2 (Logistic Top-2)** | **Next-Open (Primary)** | Nov 04 Open | Nov 11 Close | ₹422,704.50 | ₹32,729.17 | 32.73 | ₹389,975.33 | **+3.8998%** | **-142.98** | **-215.09** |
| Candidate 2 (Logistic Top-2) | Same-Close (Reference) | Nov 03 Close | Nov 11 Close | ₹414,665.35 | ₹32,720.16 | 32.72 | ₹381,945.19 | **+3.8195%** | **-123.74** | **-192.48** |
| **Equal-Weight Universe** | **Next-Open (Primary)** | Nov 04 Open | Nov 11 Close | ₹564,602.60 | ₹33,053.91 | 33.05 | ₹531,548.69 | **+5.3155%** | **0.00** | **-72.58** |
| Equal-Weight Universe | Same-Close (Reference) | Nov 03 Close | Nov 11 Close | ₹537,571.50 | ₹33,028.60 | 33.03 | ₹504,542.90 | **+5.0454%** | **0.00** | **-68.99** |
| **NIFTY 50 Benchmark** | **Next-Open (Primary)** | Nov 04 Open | Nov 11 Close | ₹637,176.34 | ₹33,050.98 | 33.05 | ₹604,125.36 | **+6.0413%** | **+72.58** | **0.00** |
| NIFTY 50 Benchmark | Same-Close (Reference) | Nov 03 Close | Nov 11 Close | ₹606,530.22 | ₹33,004.15 | 33.00 | ₹573,526.07 | **+5.7353%** | **+68.99** | **0.00** |
| **Random Top-2 Benchmark** | **Next-Open (Primary)** | Nov 04 Open | Nov 11 Close | ₹463,907.05 | ₹32,786.21 | 32.79 | ₹431,120.84 | **+4.3112%** | **-100.43** | **-173.01** |
| Random Top-2 Benchmark | Same-Close (Reference) | Nov 03 Close | Nov 11 Close | ₹548,450.00 | ₹32,915.40 | 32.92 | ₹515,534.60 | **+5.1553%** | **+10.99** | **-58.00** |
| **Cash (No-Trade)** | Passive Holding | — | — | ₹0.00 | ₹0.00 | 0.00 | ₹0.00 | **0.0000%** | **-531.55** | **-604.13** |

*All transaction records logged in [`PHASE5_2_25_BLOCK3_PORTFOLIO_RECONSTRUCTION.csv`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_25_BLOCK3_PORTFOLIO_RECONSTRUCTION.csv).*

---

## 4. Candidate 5 Filter Opportunity Cost Reconciliation

Candidate 5 predicted a downside probability of **0.5529** for AXISBANK, triggering a defensive veto, while SBIN had a downside probability of **0.3609** (cleared).

Because the operational rule reallocates 100% of capital into cleared top candidates, capital was concentrated entirely in SBIN:
- Under **Next-Open Convention B:** SBIN gained +8.8299% while AXISBANK gained +8.5004%. Reallocating to SBIN produced an incremental alpha gain of **+16.47 bps**.
- Under **Same-Close Convention B:** SBIN gained +9.3739% while AXISBANK gained +8.4124%. Reallocating to SBIN produced an incremental alpha gain of **+48.07 bps**.
- Under **Convention A (Exit Nov 09):** Incremental alpha gain was **+22.35 bps** (Next-Open) and **+53.37 bps** (Same-Close).

**Forensic Verdict:** AXISBANK was a Type I classification error (False Positive), but because SBIN strictly outperformed AXISBANK across every convention, the error carried **zero financial penalty** and yielded an incremental profit.

Recorded in [`PHASE5_2_25_CANDIDATE5_FILTER_RECONCILIATION.csv`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_25_CANDIDATE5_FILTER_RECONCILIATION.csv).

---

## 5. Bottom-Up Five-Tranche Portfolio Equity Reconstruction

To satisfy governance requirements, the continuous 5-tranche portfolio is reconstructed bottom-up from individual tranche cash balances and positions rather than applying a top-down multiplier:

| Tranche ID | Allocated Capital (₹) | Cohorts / Blocks Executed | Cohort 1 P&L (₹) | Cohort 6 P&L (₹) | Block 3 P&L (₹) | Closing Equity (₹) | Tranche TWR (%) | Portfolio Weight |
| :--- | :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **Tranche 0** | ₹2,000,000.00 | Cohort 1 + Cohort 6 + Block 3 | +₹24,310.00 | +₹87,844.26 | +₹181,043.22 | ₹2,293,197.48 | +14.6599% | 20.0% |
| **Tranche 1** | ₹2,000,000.00 | Cohort 2 $\to$ Cash Holding | -₹4,595.24 | ₹0.00 | ₹0.00 | ₹1,995,404.76 | -0.2298% | 20.0% |
| **Tranche 2** | ₹2,000,000.00 | Cohort 3 $\to$ Cash Holding | +₹6,263.35 | ₹0.00 | ₹0.00 | ₹2,006,263.35 | +0.3132% | 20.0% |
| **Tranche 3** | ₹2,000,000.00 | Cohort 4 $\to$ Cash Holding | -₹3,441.80 | ₹0.00 | ₹0.00 | ₹1,996,558.20 | -0.1721% | 20.0% |
| **Tranche 4** | ₹2,000,000.00 | Cohort 5 $\to$ Cash Holding | +₹1,930.05 | ₹0.00 | ₹0.00 | ₹2,001,930.05 | +0.0965% | 20.0% |
| **TOTAL PORTFOLIO**| **₹10,000,000.00** | **All 5 Concurrent Tranches** | **+₹24,466.36** | **+₹87,844.26** | **+₹181,043.22** | **₹10,293,353.84** | **+2.9335%** | **100.0%** |

*Verified in [`PHASE5_2_25_FIVE_TRANCHE_EQUITY_RECONSTRUCTION.csv`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_25_FIVE_TRANCHE_EQUITY_RECONSTRUCTION.csv).*
