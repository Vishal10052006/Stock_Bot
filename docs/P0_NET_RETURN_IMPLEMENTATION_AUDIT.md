# STOCK_BOT — P0 NET RETURN IMPLEMENTATION AUDIT
## PRODUCTION CODE INSPECTION, CAPITAL DENOMINATOR & SAMPLE TRADE RECALCULATION

**Authority:** Senior Quantitative Auditor, Financial Accounting Engineer and Model Governance Lead  
**Audit Date:** Friday, November 20, 2026 (System Local Time: `2026-11-20T20:00:00+05:30`)  
**Scope:** Forensic Verification of the Production Net-Return Engine against Mathematical Reconstructions  
**Code References:** `scripts/build_block4_outcome_processing.py`, `scripts/build_block4_final_metric_cost_reconciliation.py`  

---

### 1. Code Inspection Findings

The production outcome processing implementation was audited line by line:
1. **Deduction Mechanism:**
   In `scripts/build_block4_outcome_processing.py`:
   - Line 58: `TRANSACTION_FRICTION_RATE = 0.003211`
   - Line 157: `net_ret = g_ret - TRANSACTION_FRICTION_RATE`
   - Line 233: `top2_net = top2_gross - TRANSACTION_FRICTION_RATE`
   - Line 363: `filtered_net = (filtered_gross - TRANSACTION_FRICTION_RATE) if len(c1_filtered) > 0 else 0.0`
   - Line 135: `nifty_net = nifty_gross - TRANSACTION_FRICTION_RATE`
   - Line 137: `univ_net = univ_gross - TRANSACTION_FRICTION_RATE`
2. **Capital Denominator Standard:**
   Friction is deducted directly from the gross percentage return. This is algebraically equivalent to deducting $₹321.10$ from fixed entry capital $C = ₹100,000$.
3. **Uniformity Across Candidates & Benchmarks:**
   The exact same $32.11\text{ bps}$ ($0.003211$) rate is deducted from candidates and benchmarks alike.
4. **Defensive Cash Veto Exception:**
   When Candidate 5 triggers a 100% Cash allocation (as occurred in Block 4), gross return is $0.0$ and friction is $0.0$, yielding net return $0.0000\%$. Cash holdings incur zero transaction costs.

---

### 2. Sample Trade Recalculation Walkthrough (Block 4 Candidate 1 Top-2)

- **Instrument 1 (RELIANCE):**
  - Entry Price: $₹1,360.00$
  - Exit Price: $₹1,388.10$
  - Individual Gross Return: $\frac{1388.10 - 1360.00}{1360.00} = \frac{28.10}{1360.00} = +0.02066176$ ($+2.0662\%$)
- **Instrument 2 (TCS):**
  - Entry Price: $₹2,380.00$
  - Exit Price: $₹2,319.10$
  - Individual Gross Return: $\frac{2319.10 - 2380.00}{2380.00} = \frac{-60.90}{2380.00} = -0.02558824$ ($-2.5588\%$)
- **Top-2 Portfolio Gross Return:**
  $$R_{\text{gross}} = 0.50 \times (+0.02066176) + 0.50 \times (-0.02558824) = -0.00246324 \approx \mathbf{-0.2463\%}$$
- **Deduction of Friction:**
  $$R_{\text{net}} = -0.00246324 - 0.00321100 = -0.00567424 \approx \mathbf{-0.5674\%}$$
- **Production Output Comparison:**
  - Production `BLOCK_04_PREDICTION_OUTCOME_LEDGER.csv`: Gross = `-0.002463`, Net = `-0.005674`
  - Difference: **$0.0000\%$ (Exact match to 6 decimal places)**.

**Audit Verdict:** The production net-return engine matches the independent mathematical reconstruction with 100% precision.
