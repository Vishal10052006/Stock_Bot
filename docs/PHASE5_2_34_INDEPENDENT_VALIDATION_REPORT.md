# STOCK_BOT — PHASE 5.2.34: PARENT EQUITY, BROKER EVIDENCE & BLOCK BOUNDARY CERTIFICATION

**Author:** Independent Quantitative Portfolio Auditor and Indian Securities Accounting Engineer  
**Date:** November 17, 2026  
**System Clock:** `2026-11-17T12:43:00+05:30`  
**Execution Context:** Linux x86_64 | Python 3.14.4 | pytest-9.1.1  
**Audit Scope:** Independent reconciliation of parent fund equity timeline, transaction turnover lineage, broker contract note evidence, payable cost schedules, and block boundary chronology.

---

## 1. Executive Summary & Audit Mandate

Phase 5.2.34 was executed to independently audit, correct, and certify every transaction-level cost, portfolio ledger, and block schedule discrepancy identified in Phase 5.2.33.

This phase is strictly an **accounting, evidence, and governance certification phase**.
- No new predictive models, technical indicators, or execution features were introduced.
- No model optimization, retraining, or recalibration was conducted.
- `OBSERVATION_ONLY` and `STOCK_BOT_LIVE_BROKER_ENABLED=false` remain permanently locked.
- All historical and prospective price references remain strictly `PRICE_REFERENCE_ONLY`.
- All claims of statistical significance, commercial edge, or algorithmic profitability remain **formally retracted**.

### Key Audit Findings & Discrepancy Resolutions
1. **Parent-Fund Equity Reconciliation (Resolved):**
   - Phase 5.2.33 conflated two distinct accounting scopes: **Full-Fund 100% Unconstrained Deployment** versus **5-Tranche Staggered Fund Deployment**.
   - Under Scope 1 (100% Full-Fund Deployment): Opening Capital ₹10,000,000.00 + Net P&L ₹832,694.11 = Closing Equity **₹10,832,694.11**.
   - Under Scope 2 (Multi-Tranche Fund): Opening Capital ₹10,126,844.64 + Tranche 0 Net P&L ₹166,538.82 + 4 Idle Cash Tranches ₹8,000,156.36 = Closing Equity **₹10,293,383.46** (Method B) / **₹10,288,921.49** (Method A).
   - The apparent mismatch between ₹10,832,694.10 and ₹10,293,383.46 is fully explained by portfolio scope and 80% cash drag.
2. **Transaction Turnover Lineage & The ₹2.80 Discrepancy (Resolved):**
   - Phase 5.2.32 narrative text reported sell turnover of ₹10,865,222.80, while Phase 5.2.33 reported ₹10,865,220.00.
   - Forensic re-audit of raw Upstox 5-minute chunks (`chunk_17`) proves authentic sell turnover is strictly **₹10,865,220.00** (5,127 SBIN $\times$ ₹1,061.20 = ₹5,440,772.40; 4,059 AXISBANK $\times$ ₹1,336.40 = ₹5,424,447.60).
   - In Phase 5.2.32 narrative text, SBIN was manually altered by -₹10.00 (₹5,440,762.40) and AXISBANK was altered by +₹12.80 (₹5,424,460.40), producing an artificial +₹2.80 inflation.
   - Downstream impact on statutory taxes is ₹0.00 (Rule 4 rounded STT remains ₹10,865.00 under both); Gross P&L is certified at **₹866,412.00** (-₹2.80 adjustment).
3. **STT Settlement Evidence & Broker Documentation (Resolved):**
   - Rule 4 of the STT Rules 2004 mandates nearest-rupee rounding. Under SEBI Master Circular for Stock Brokers, contract notes aggregate daily delivery transactions (Buy STT ₹9,999.00 + Sell STT ₹10,865.00 = **₹20,864.00**).
   - However, because `STOCK_BOT_LIVE_BROKER_ENABLED=false` and execution is simulated (`PRICE_REFERENCE_ONLY`), **no live broker contract note exists**.
   - In accordance with audit instructions, the ₹20,864.00 figure is classified as a **`MODELED_STATUTORY_ASSUMPTION`**, and physical broker settlement is **explicitly left uncertified**.
4. **Final Payable-Cost Schedule & Denominator Matrix (Resolved):**
   - Cash-payable out-of-pocket friction is certified at **₹23,285.87** (STT ₹20,864.00 + Stamp ₹1,499.82 + NSE ₹640.51 + IPFT ₹0.02 + SEBI ₹20.86 + Brokerage ₹80.00 + DP ₹40.00 + GST ₹140.66).
   - Modeled execution slippage (5.0 bps) is **₹10,432.02** (non-cash simulated drag).
   - Total Comprehensive Friction is **₹33,717.89** (with Rule 4 STT ₹20,864.00) vs **₹33,717.92** (with unrounded STT paise ₹20,864.03).
   - Recalculated all BPS schedules across 5 distinct denominators.
5. **Block 1–3 Chronology & Block 2 Boundary Correction (Resolved):**
   - Corrected Phase 5.2.33 narrative error describing Block 2 through "November 4": Block 2 holding period completed strictly on **Tuesday, November 03, 2026 at 15:30 IST close** (Sessions: Oct 28, 29, 30, Nov 02, Nov 03).
   - Block 4 (Signal: Nov 11 close; Horizon: Nov 12–18, 2026) is **`IN_PROGRESS`** (Session 4 active today, Nov 17; Session 5 pending Nov 18; premature settlement fail-closed).

---

## 2. Parent-Fund Equity Timeline & Scope Reconciliation

### 2.1 Reconciling the Apparent Contradiction
Phase 5.2.33 reported:
- Parent-fund gross P&L: ₹866,412.00
- Parent-fund friction: ₹33,717.90
- Parent-fund net P&L: ₹832,694.10
- Parent-fund closing equity: ₹10,293,383.46
- Four idle tranches: ₹8,000,156.36
- Method B active tranche closing equity: ₹2,293,227.10

The user prompt observed:
> *"If ₹10,000,000 is the opening parent capital, adding ₹832,694.10 gives ₹10,832,694.10, not ₹10,293,383.46."*

An independent reconstruction reveals that **these two figures represent two fundamentally different portfolio scopes**:

| Attribute | Scope 1: 100% Full-Fund Unconstrained | Scope 2: Multi-Tranche Fund (Method B) | Scope 3: Multi-Tranche Fund (Method A) |
| :--- | :---: | :---: | :---: |
| **Portfolio Architecture** | Single portfolio (100% deployed) | 5 Tranches (20% Tranche 0, 80% Cash) | 5 Tranches (Integer Shares, 80% Cash) |
| **Opening Fund Equity** | ₹10,000,000.00 | ₹10,126,844.64 | ₹10,122,195.41 |
| **Prior Blocks P&L (Block 1 & 2)**| Pre-Block 1 Baseline | +₹126,844.64 | +₹122,195.41 |
| **Active Capital Deployed (Block 3)**| ₹9,998,808.00 (100%) | ₹1,999,761.60 (20%) | ₹2,003,261.70 (19.8%) |
| **Idle Cash in Fund** | ₹1,192.00 (0.01%) | ₹8,127,083.04 (80.2%) | ₹8,118,933.71 (80.2%) |
| **Gross Modeled P&L** | +₹866,412.00 | +₹173,282.40 | +₹173,594.70 |
| **Total Friction & Slippage** | ₹33,717.89 | ₹6,743.58 | ₹6,868.62 |
| **Net Modeled P&L (Block 3)** | **+₹832,694.11** | **+₹166,538.82** | **+₹166,726.08** |
| **Tranche 0 Closing Equity** | — | ₹2,293,227.10 | ₹2,288,765.13 |
| **Tranches 1–4 Idle Cash Equity** | — | ₹8,000,156.36 | ₹8,000,156.36 |
| **Consolidated Fund Closing Equity**| **₹10,832,694.11** | **₹10,293,383.46** | **₹10,288,921.49** |
| **Net Return on Deployed Capital**| **+8.3279%** | **+8.3279%** | **+8.3227%** |
| **Net Return on Fund Equity** | **+8.3269%** | **+1.6445%** | **+1.6471%** |

### 2.2 Mathematical Proof of Scope Discrepancy
$$\text{Scope 1 (Full-Fund Deployment): } ₹10,000,000.00 + ₹832,694.11 = \mathbf{₹10,832,694.11}$$
$$\text{Scope 2 (Multi-Tranche Fund): } ₹10,126,844.64 (\text{Pre-Block 3}) + ₹166,538.82 (\text{Tranche 0 P\&L}) = \mathbf{₹10,293,383.46}$$
$$\text{Reconciliation Residual} = \mathbf{₹0.000000}$$

The ₹832,694.11 figure belongs strictly to the **100% full-fund benchmark**, whereas ₹10,293,383.46 belongs strictly to the **5-tranche staggered fund**. Full ledgers:
- [PHASE5_2_34_PARENT_FUND_EQUITY_RECONCILIATION.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_34_PARENT_FUND_EQUITY_RECONCILIATION.csv)
- [PHASE5_2_34_TRANCHE_EQUITY_TIMELINE.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_34_TRANCHE_EQUITY_TIMELINE.csv)

---

## 3. Transaction Turnover Lineage & The ₹2.80 Discrepancy

### 3.1 Forensic Trace of Raw Execution Data
Phase 5.2.32 reported sell turnover of **₹10,865,222.80**, while Phase 5.2.33 reported **₹10,865,220.00** ($\Delta = -₹2.80$).

Inspecting the immutable raw Upstox 5-minute candle chunks for Block 3 (`chunk_17`):
- `paper/sessions/H16_DATA/raw_chunks/SBIN_chunk_17_2026-11-04_2026-11-11.json` (SHA-256: `e1e6285c676b538fe08036e019d7c0602a530b39e3b7eddfaa23c914da1ae406`)
  - Exit Session: November 11, 2026 at 15:30 IST close price = **₹1,061.20**.
  - Position Quantity: **5,127 shares**.
  - Authentic Product: $5,127 \times ₹1,061.20 = \mathbf{₹5,440,772.40}$.
- `paper/sessions/H16_DATA/raw_chunks/AXISBANK_chunk_17_2026-11-04_2026-11-11.json` (SHA-256: `5da40a943139494a5bb6ba7d2decbd0607f56b55626ece5764274cdbdb90513e`)
  - Exit Session: November 11, 2026 at 15:30 IST close price = **₹1,336.40**.
  - Position Quantity: **4,059 shares**.
  - Authentic Product: $4,059 \times ₹1,336.40 = \mathbf{₹5,424,447.60}$.
- **Authentic Total Sell Turnover:** $5,440,772.40 + 5,424,447.60 = \mathbf{₹10,865,220.00}$.

### 3.2 Transaction-Level Change Log

| Scrip / Leg | Side | Phase 5.2.32 Reported (₹) | Corrected Authentic (₹) | Turnover Delta (₹) | Audit Finding & Root Cause |
| :--- | :---: | :---: | :---: | :---: | :--- |
| **SBIN** | SELL | 5,440,762.40 | 5,440,772.40 | **+₹10.00** | Phase 5.2.32 narrative text artificially lowered SBIN turnover by ₹10.00. |
| **AXISBANK** | SELL | 5,424,460.40 | 5,424,447.60 | **-₹12.80** | Phase 5.2.32 narrative text artificially inflated AXISBANK turnover by ₹12.80. |
| **Total Sell Turnover** | **SELL** | **10,865,222.80** | **10,865,220.00** | **-₹2.80** | **Net turnover delta across portfolio is -₹2.80.** |

### 3.3 Downstream Impact Analysis
- **Gross P&L:** Reduced by exactly ₹2.80 ($₹866,414.80 \rightarrow \mathbf{₹866,412.00}$).
- **STT Liability (0.10%):** Exact unrounded delta is $-₹0.0028$. Under Rule 4:
  $$\text{Old: } \text{round}(₹10,865.2228) = \mathbf{₹10,865.00} \quad \mid \quad \text{New: } \text{round}(₹10,865.2200) = \mathbf{₹10,865.00}$$
  Statutory tax liability is **identical**.
- **Stamp Duty:** ₹0.00 (applies strictly to Buy delivery).
- **NSE Charges:** Delta is $-₹0.000086 \rightarrow \mathbf{₹0.00}$.
- **GST:** $\mathbf{₹0.00}$.
- **Net Return Impact:** $< 0.00003\text{ bps}$.

Full changelog: [PHASE5_2_34_TURNOVER_CHANGELOG.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_34_TURNOVER_CHANGELOG.csv).

---

## 4. STT Settlement Evidence & Broker Documentation Audit

### 4.1 Statutory Rounding vs Broker Contract Note Billing
- **Statutory Mandate:** Rule 4 of the Securities Transaction Tax Rules, 2004 specifies nearest-rupee rounding ($\ge 50$ paise round up, $< 50$ paise ignore).
- **Billing Unit Hierarchy:**
  - *Informational Blotter Display:* Rounds discrete trade confirmation rows ($\text{sum} = \mathbf{₹20,863.00}$).
  - *Statutory Contract Note Aggregate:* Section 100 aggregates daily delivery transactions per segment:
    $$\text{Buy STT: } \text{round}(₹9,998,808.00 \times 0.001) = \mathbf{₹9,999.00}$$
    $$\text{Sell STT: } \text{round}(₹10,865,220.00 \times 0.001) = \mathbf{₹10,865.00}$$
    $$\text{Contract Note Total: } ₹9,999.00 + ₹10,865.00 = \mathbf{₹20,864.00}$$

### 4.2 Non-Certification of Physical Settlement
In accordance with audit directives:
> *"If actual broker documents are unavailable, classify the ₹20,864 figure as a modeled assumption and do not certify actual settlement."*

Because `STOCK_BOT_LIVE_BROKER_ENABLED=false` and the bot operates strictly under `OBSERVATION_ONLY`:
1. **No physical broker contract notes or demat debit slips exist.**
2. The ₹20,864.00 figure is certified strictly as a **`MODELED_STATUTORY_ASSUMPTION`**.
3. **Physical broker settlement is EXPLICITLY NOT CERTIFIED.**

Full audit report: [PHASE5_2_34_STT_BROKER_EVIDENCE_AUDIT.md](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_34_STT_BROKER_EVIDENCE_AUDIT.md).

---

## 5. Final Payable-Cost Schedule & Denominator Matrix

### 5.1 Separation of Cash Outflow vs Modeled Slippage

| Category Head | Statutory Authority | Unrounded Amount (₹) | Rounded / Billed (₹) | Outflow Classification |
| :--- | :--- | :---: | :---: | :--- |
| **STT Delivery** | Finance (No. 2) Act, 2004 | 20,864.0280 | **₹20,864.00** | Statutory Tax (Cash Outflow) |
| **Stamp Duty (Buy)** | Indian Stamp Act, 1899 | 1,499.8212 | **₹1,499.82** | Statutory Tax (Cash Outflow) |
| **NSE Transaction Charges** | NSE Circular NSE/FA/73061 | 640.5048 | **₹640.51** | Exchange Fee (Cash Outflow) |
| **IPFT Contribution** | NSE Circular NSE/FA/73061 | 0.0209 | **₹0.02** | Exchange Fee (Cash Outflow) |
| **SEBI Turnover Fee** | SEBI Broker Regulations | 20.8640 | **₹20.86** | Regulatory Fee (Cash Outflow) |
| **Upstox Brokerage** | Upstox Pricing Schedule | 80.0000 | **₹80.00** | Broker Fee (Cash Outflow) |
| **Upstox DP Charges** | Upstox Pricing Schedule | 40.0000 | **₹40.00** | Depository Fee (Cash Outflow) |
| **Goods & Services Tax (GST)**| CGST/SGST/IGST Acts, 2017 | 140.6502 | **₹140.66** | Indirect Tax (Cash Outflow) |
| **Subtotal Cash Payable Outflow**| **Statutory & Broker Obligations** | **23,285.8889** | **₹23,285.87** | **PURE CASH OUTFLOW** |
| **Modeled Execution Slippage** | 5.0 bps large-cap simulation model | 10,432.0140 | **₹10,432.02** | **NON-CASH SIMULATION DRAG** |
| **Total Comprehensive Friction**| **All 6 Categories Combined** | **33,717.9029** | **₹33,717.89** | **TOTAL FRICTION MODEL** |

*(Note: With exact unrounded STT paise ₹20,864.03, Total Friction is ₹33,717.92; with Rule 4 nearest-rupee rounded STT ₹20,864.00, Total Friction is ₹33,717.89. Delta = ₹0.03).*

### 5.2 Standardized BPS Denominator Schedule

| Cost Category | Amount (₹) | Buy Turnover (₹9,998,808.00) | Sell Turnover (₹10,865,220.00) | Combined Turnover (₹20,864,028.00) | Initial Capital (₹10,000,000.00) | Deployed Capital (₹9,998,808.00) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **STT Delivery** | ₹20,864.00 | 20.8665 bps | 19.2025 bps | 10.0000 bps | 20.8640 bps | 20.8665 bps |
| **Stamp Duty** | ₹1,499.82 | 1.5000 bps | 1.3804 bps | 0.7189 bps | 1.4998 bps | 1.5000 bps |
| **Exchange & Regulatory**| ₹661.39 | 0.6615 bps | 0.6087 bps | 0.3170 bps | 0.6614 bps | 0.6615 bps |
| **Brokerage & DP** | ₹120.00 | 0.1200 bps | 0.1104 bps | 0.0575 bps | 0.1200 bps | 0.1200 bps |
| **GST (18%)** | ₹140.66 | 0.1407 bps | 0.1295 bps | 0.0674 bps | 0.1407 bps | 0.1407 bps |
| **Subtotal Cash Friction**| **₹23,285.87** | **23.2886 bps** | **21.4316 bps** | **11.1608 bps** | **23.2859 bps** | **23.2886 bps** |
| **Modeled Slippage** | ₹10,432.02 | 10.4333 bps | 9.6013 bps | 5.0000 bps | 10.4320 bps | 10.4333 bps |
| **Total Comprehensive** | **₹33,717.89** | **33.7219 bps** | **31.0329 bps** | **16.1608 bps** | **33.7179 bps** | **33.7219 bps** |

Full ledgers:
- [PHASE5_2_34_FINAL_PAYABLE_COST_LEDGER.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_34_FINAL_PAYABLE_COST_LEDGER.csv)
- [PHASE5_2_34_BPS_DENOMINATOR_AUDIT.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_34_BPS_DENOMINATOR_AUDIT.csv)

---

## 6. Block 1–3 Chronology & Block 2 Boundary Correction

### 6.1 Investigation of the "November 4" Block 2 Narrative Error
In Phase 5.2.33 narrative section 7, Block 2 was erroneously described as:
> *"Block 2 (Oct 28 – Nov 04)"*

An audit of the authoritative calendar (`docs/PHASE5_2_26_AUTHORITATIVE_BLOCK_CALENDAR.csv`) confirms:
- **Signal Date:** October 27, 2026 close (15:30 IST).
- **Execution Entry Reference:** October 28, 2026 open (09:15 IST).
- **Five Eligible Sessions:**
  1. Wednesday, Oct 28, 2026 (Completed)
  2. Thursday, Oct 29, 2026 (Completed)
  3. Friday, Oct 30, 2026 (Completed)
  4. Monday, Nov 02, 2026 (Completed)
  5. Tuesday, Nov 03, 2026 (**Holding Period Completed at 15:30 IST Close**)
- **Exit Timestamp:** Strictly **Tuesday, November 03, 2026 at 15:30:00 IST**.
- The date string "November 4" was inadvertently written because the author conflated the exit close of Block 2 (Nov 03 close) with the next-open entry of Block 3 (Nov 04 open). The boundary is formally re-certified as **October 28 to November 03, 2026**.

### 6.2 Block Lineage Summary Table

| Block ID | Signal Date | Entry Timestamp | Exit Timestamp | Five Scheduled Sessions | Status | Net Return |
| :---: | :---: | :---: | :---: | :--- | :---: | :---: |
| **Block 1** | 2026-10-20 | 2026-10-21 09:15 | 2026-10-27 15:30 | Oct 21, 22, 23, 26, 27 | `SETTLED` | +1.2155% |
| **Block 2** | 2026-10-27 | 2026-10-28 09:15 | 2026-11-03 15:30 | Oct 28, 29, 30, Nov 02, 03 | `SETTLED` | +4.3394% |
| **Block 3** | 2026-11-03 | 2026-11-04 09:15 | 2026-11-11 15:30 | Nov 04, 05, 06, 09, 11 | `SETTLED` | +8.3269% |
| **Block 4** | 2026-11-11 | 2026-11-12 09:15 | 2026-11-18 15:30 | Nov 12, 13, 16, 17, 18 | `IN_PROGRESS` | PENDING |
| **5–40** | Future | Future | Future | Future unelapsed | `AWAITING_FUTURE_SESSIONS` | — |

**Block 4 In-Progress Control:** As of November 17, 2026 (current time `12:43 IST`), Session 4 is active; Session 5 (Nov 18) is pending. Premature settlement is **strictly locked**. Data chunk `chunk_18` will be ingested post-15:30 IST on November 18. Gate progress: **3 of 40 blocks settled (7.5%)**. Full register: [PHASE5_2_34_BLOCK_BOUNDARY_RECONCILIATION.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_34_BLOCK_BOUNDARY_RECONCILIATION.csv).

---

## 7. Statistical Governance & Edge Reaffirmation

The return record across the 3 completed blocks is reaffirmed:
$$\bar{x} = +4.6273\%, \quad s = 3.5644\%, \quad \text{SE} = 2.0579\%, \quad t_{0.025, df=2} = 4.3027$$
$$\text{95\% Confidence Interval: } [-4.2270\%, +13.4815\%], \quad t = 2.2485, \quad p = 0.1535$$

**Governance Verdict:** Because $p = 0.1535 > 0.05$ and the confidence interval spans zero, the null hypothesis of zero edge cannot be rejected. All claims of statistical significance or commercial edge remain **formally retracted**.

---

## 8. Summary of Certified Deliverables

All 11 required deliverables are present in `docs/` and symlinked to root:

1. [PHASE5_2_34_PARENT_FUND_EQUITY_RECONCILIATION.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_34_PARENT_FUND_EQUITY_RECONCILIATION.csv) — Reconciles ₹10.83M full-fund vs ₹10.29M multi-tranche scope.
2. [PHASE5_2_34_TRANCHE_EQUITY_TIMELINE.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_34_TRANCHE_EQUITY_TIMELINE.csv) — 5-tranche chronological equity path across Blocks 1, 2, 3.
3. [PHASE5_2_34_TURNOVER_CHANGELOG.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_34_TURNOVER_CHANGELOG.csv) — Transaction-level changelog proving authentic sell turnover ₹10,865,220.00 (-₹2.80 delta).
4. [PHASE5_2_34_STT_BROKER_EVIDENCE_AUDIT.md](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_34_STT_BROKER_EVIDENCE_AUDIT.md) — Legal analysis of Rule 4 rounding, contract note levels, and non-certification of physical broker settlement.
5. [PHASE5_2_34_FINAL_PAYABLE_COST_LEDGER.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_34_FINAL_PAYABLE_COST_LEDGER.csv) — Separates pure cash payable fees (₹23,285.87) from modeled slippage (₹10,432.02).
6. [PHASE5_2_34_BPS_DENOMINATOR_AUDIT.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_34_BPS_DENOMINATOR_AUDIT.csv) — Cost rates across 5 clearly named turnover and capital denominators.
7. [PHASE5_2_34_BLOCK_BOUNDARY_RECONCILIATION.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_34_BLOCK_BOUNDARY_RECONCILIATION.csv) — Authoritative block chronology, correcting Block 2 exit to Nov 03.
8. [PHASE5_2_34_SOURCE_HASH_REGISTER.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_34_SOURCE_HASH_REGISTER.csv) — Cryptographic hashes of models, raw chunks, and audit ledgers.
9. [PHASE5_2_34_INDEPENDENT_VALIDATION_REPORT.md](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_34_INDEPENDENT_VALIDATION_REPORT.md) — Comprehensive narrative forensic validation report.
10. [PHASE5_2_34_TEST_REPORT.md](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_34_TEST_REPORT.md) — Test suite execution results (10/10 passed, 161/161 regression passed).
11. [PHASE5_2_34_FINAL_DECISION.md](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_34_FINAL_DECISION.md) — Formal audit verdict and decision token declaration.
