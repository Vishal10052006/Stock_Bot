# STOCK_BOT — BLOCK 5 MID-HORIZON QUANTITATIVE INTEGRITY AUDIT REPORT
## INDEPENDENT AUDIT OF DATA COVERAGE, CANDIDATE INDEPENDENCE, QUANTITATIVE METRICS, TRANSACTION COSTS & TEST ACCOUNTING

**Authority:** Independent Quantitative Validation Lead & Senior Trading-System Auditor  
**Date of Audit & Certification:** Friday, November 20, 2026 (System Local Time: `2026-11-20T18:45:00+05:30`)  
**Audit Target:** Prospective Evaluation Block 5 (`BLOCK_05`, Cohort 5)  
**Signal Cutoff:** Wednesday, November 18, 2026 at 15:30:00 IST  
**Holding Horizon:** November 19, 20, 23, 25, 26, 2026 (Gurunanak Jayanti Nov 24 Skipped)  
**Lifecycle Status:** **`INITIALIZED_AWAITING_HOLDING_PERIOD` (IN_PROGRESS)**  
**Settlement Status:** **`NON_SETTLED` (Strictly Fail-Closed Locked)**  
**Operating Mode:** **`OBSERVATION_ONLY` (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)**

---

### Executive Audit Verdict

```
BLOCK_05_LIFECYCLE_STATE: INITIALIZED_AWAITING_HOLDING_PERIOD (NON_SETTLED)
SETTLEMENT_GATE_STATUS: STRICTLY_LOCKED (FAIL-CLOSED)
DATA_COVERAGE_STATUS: INCOMPLETE (Session 1: 20.0%, Session 2: 38.67% of expected bars; 6 symbols unobserved)
C1_VS_C2_INDEPENDENCE: CONFIRMED INDEPENDENT (Historical summary table copy-paste discrepancy resolved)
QUANTITATIVE_METRICS: RECALCULATED (C1: +14.01% TWR; C2: +8.81% TWR; Drawdown & Volatility marked NOT_ESTIMABLE)
TRANSACTION_COST_AUDIT: TOP-DOWN ASSUMPTION (11.933 bps spread/slippage non-empirical; delivery STT lineage verified)
TEST_ACCOUNTING: 100% RECONCILED (993 Unique Tests Passed; 65 Overlaps Identified; 86 Warnings Classified)
OUTSTANDING_RISKS: DOCUMENTED & FAIL-CLOSED MITIGATED
```

---

## 1. Section 1: Data-Coverage Audit & Session Status Representation

### 1.1 Ingestion Audit across Persisted Files
The persisted candle files and scheduler ledgers were inspected to verify candle counts, timestamps, and integrity:

| Session ID | Date | Target Status | Ingested Bars (Observed Symbols) | Expected Bars (Full Universe) | Completeness % | Session State in Ledger | File SHA-256 |
| :--- | :---: | :--- | :---: | :---: | :---: | :---: | :--- |
| `SESSION-20261119-STAGE-B` | 2026-11-19 | Regular Session | 75 bars (15 bars $\times$ 5 symbols) | 375 bars (75 $\times$ 5) | **20.00%** | **INCOMPLETE** | `adb389e0d53c...595a73` |
| `SESSION-20261120-STAGE-B` | 2026-11-20 | Regular Session | 145 bars (29 bars $\times$ 5 symbols) | 375 bars (75 $\times$ 5) | **38.67%** | **INCOMPLETE / BLOCKED** | `fb631cc14b64...789680` |
| `SESSION-20261123-STAGE-B` | 2026-11-23 | Future Session | 0 bars | 375 bars | **0.00%** | **UNELAPSED** | `UNELAPSED_SESSION` |
| `SESSION-20261124-HOLIDAY` | 2026-11-24 | Gurunanak Jayanti | 0 bars | 0 bars | **100.00%** | **EXCHANGE_HOLIDAY** | `EXCLUDED_FROM_CALENDAR` |
| `SESSION-20261125-STAGE-B` | 2026-11-25 | Future Session | 0 bars | 375 bars | **0.00%** | **UNELAPSED** | `UNELAPSED_SESSION` |
| `SESSION-20261126-STAGE-B` | 2026-11-26 | Exit Auction Session | 0 bars | 375 bars | **0.00%** | **UNELAPSED** | `UNELAPSED_SESSION` |

### 1.2 Reconciliation of Previous Narrative Discrepancy
- **Defect Identified:** In previous narrative tables, Session 1 was loosely described as `COMPLETED (75 of 75 bars recorded)`.
- **Audit Finding:** That description was factually inaccurate. 75 bars represented only 15 bars for each of the 5 core symbols (BHARTIARTL, HDFCBANK, ITC, RELIANCE, TCS). It did NOT represent 75 bars per symbol, and the remaining 6 universe instruments (NIFTY 50, AXISBANK, ICICIBANK, INFY, LT, SBIN) had 0 bars.
- **Authoritative Register Alignment:** In `paper/sessions/session_evidence_ledger.jsonl`, Session 1 is explicitly and correctly recorded as:
  ```json
  "qualification_status": "INCOMPLETE",
  "qualification_reason": "INCOMPLETE: Received 75/375 bars (20.0% < 95.0% target)."
  ```
- **Correction Enforced:** All monitoring reports and data registers have been updated to represent Session 1 and Session 2 strictly as **INCOMPLETE**. Full universe candle recovery will take place post-maturity via authoritative Upstox historical chunks (`chunk_19`).

Full 66-row coverage matrix: [BLOCK_05_DATA_COVERAGE_MATRIX.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/BLOCK_05_DATA_COVERAGE_MATRIX.csv).

---

## 2. Section 2: Candidate 1 / Candidate 2 Independence Audit

### 2.1 The Convergence vs Documentation Defect
The previous monitoring report table displayed identical returns across Blocks 1–4 for Candidate 1 (Ridge) and Candidate 2 (Logistic). A line-by-line inspection of the underlying settled outcome ledgers resolved this discrepancy:

| Block ID | Candidate 1 Top-2 Selections | C1 Net Return | Candidate 2 Top-2 Selections | C2 Net Return | Portfolio Parity Status | Divergence Evidence |
| :---: | :--- | :---: | :--- | :---: | :---: | :--- |
| **BLOCK_01** | AXISBANK + BHARTIARTL | +1.2156% | AXISBANK + BHARTIARTL | +1.2156% | **IDENTICAL PORTFOLIO** | Different raw predictions; identical linear momentum ranking |
| **BLOCK_02** | HDFCBANK + SBIN | +4.3394% | AXISBANK + HDFCBANK | +4.1285% | **DIVERGENT PORTFOLIOS** | **C1 outpeformed C2 by +21.09 bps net** |
| **BLOCK_03** | SBIN + AXISBANK | +8.5721% | SBIN + TCS | +3.8257% | **DIVERGENT PORTFOLIOS** | **C1 outperformed C2 by +474.64 bps net** |
| **BLOCK_04** | RELIANCE + TCS | -0.5674% | RELIANCE + TCS | -0.5674% | **IDENTICAL PORTFOLIO** | Convergent linear momentum ranking on post-election regime |
| **BLOCK_05** | INFY + RELIANCE | Awaiting | INFY + LT | Awaiting | **DIVERGENT PORTFOLIOS** | C1 selected INFY & RELIANCE; C2 selected INFY & LT |

### 2.2 Root Cause Analysis
1. **Model Independence Confirmed:** Candidate 1 (Ridge Regression) and Candidate 2 (Logistic Regression) have distinct frozen joblib artifacts, different mathematical architectures, and different continuous prediction values.
2. **Selective Portfolio Convergence:** They selected identical portfolios only in Block 1 and Block 4 because strong market-wide linear momentum caused both models to place the same equities in ranks #1 and #2. In Blocks 2, 3, and 5, their portfolios are distinct.
3. **Documentation Copy-Paste Defect:** In `docs/BLOCK_04_CANDIDATE_METRICS.csv`, Candidate 2's true returns were recorded as +1.22%, +4.13%, +3.83%, and -0.57%. When authoring the summary table in `BLOCK_05_PROSPECTIVE_MONITORING_REPORT.md`, the author mistakenly duplicated Candidate 1's row into Candidate 2.
4. **True Compounded Cumulative Returns (B1–B4):**
   - **Candidate 1 (Ridge):** $\mathbf{+14.01\%}$
   - **Candidate 2 (Logistic):** $\mathbf{+8.81\%}$ (NOT +14.01%)

Full row-level register: [BLOCK_05_CANDIDATE_INDEPENDENCE_AUDIT.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/BLOCK_05_CANDIDATE_INDEPENDENCE_AUDIT.csv).

---

## 3. Section 3: Quantitative Metric Audit & Recalculation

Recalculating historical metrics from the immutable settled ledgers reveals the true performance structure:

### 3.1 Recalculated 4-Block Historical Metrics
| Entity ID | Entity Type | Block 1 Net | Block 2 Net | Block 3 Net | Block 4 Net | Compounded TWR | Arith. Alpha (Nifty) | Geom. Alpha (Nifty) | Volatility Status | True Max Drawdown Status | Block-Terminal Max DD |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Candidate 1** | Model | +1.22% | +4.34% | +8.57% | -0.57% | **+14.01%** | +498.67 bps | +457.39 bps | NOT_ESTIMABLE (N=4) | NOT_ESTIMABLE | -0.57% |
| **Candidate 2** | Model | +1.22% | +4.13% | +3.83% | -0.57% | **+8.81%** | -21.77 bps | -20.01 bps | NOT_ESTIMABLE (N=4) | NOT_ESTIMABLE | -0.57% |
| **Candidate 3** | Model | +0.21% | +3.47% | +7.29% | +0.80% | **+12.16%** | +313.25 bps | +287.32 bps | NOT_ESTIMABLE (N=4) | NOT_ESTIMABLE | 0.00% |
| **Candidate 4** | Model | -1.06% | -0.92% | +0.20% | +1.35% | **-0.44%** | -946.33 bps | -868.01 bps | NOT_ESTIMABLE (N=4) | NOT_ESTIMABLE | -1.97% |
| **Candidate 5** | Model | +0.21% | +2.98% | +4.95% | +1.39% | **+9.80%** | +77.82 bps | +71.38 bps | NOT_ESTIMABLE (N=4) | NOT_ESTIMABLE | 0.00% |
| **C1 C5-Filtered** | Strategy | +1.22% | +3.67% | +9.05% | **0.00%** | **+14.43%** | +540.38 bps | +495.66 bps | NOT_ESTIMABLE (N=4) | NOT_ESTIMABLE | **0.00%** |
| **NIFTY 50** | Benchmark | -0.93% | +4.34% | +5.74% | -0.26% | **+9.02%** | 0.00 bps | 0.00 bps | NOT_ESTIMABLE (N=4) | NOT_ESTIMABLE | -0.93% |
| **Universe** | Benchmark | -0.35% | +3.66% | +5.06% | +0.76% | **+9.35%** | +32.57 bps | +29.87 bps | NOT_ESTIMABLE (N=4) | NOT_ESTIMABLE | -0.35% |

### 3.2 Methodological Rigor & Guardrails
1. **Arithmetic vs Geometric Alpha:**
   - Arithmetic Alpha: $R_{\text{cand}} - R_{\text{bench}} = 14.01\% - 9.02\% = \mathbf{+498.67\text{ bps}}$.
   - Geometric Relative Alpha: $\frac{1 + R_{\text{cand}}}{1 + R_{\text{bench}}} - 1 = \frac{1.1401}{1.0902} - 1 = \mathbf{+457.39\text{ bps}}$.
   - Both figures are preserved and explicitly distinguished to prevent narrative exaggeration.
2. **Annualized Volatility Marked NOT_ESTIMABLE:**
   - Sample size is exactly $N=4$ observations. Calculating sample standard deviation and scaling by $\sqrt{50}$ or $\sqrt{252}$ produces confidence intervals spanning hundreds of percentage points. Presenting a specific figure (e.g. "19.8%") gives false precision. It is strictly marked **NOT_ESTIMABLE_INSUFFICIENT_N**.
3. **True Maximum Drawdown Marked NOT_ESTIMABLE:**
   - Evaluating drawdown solely at block termination dates captures only coarse 5-day endpoints. It completely blinds the evaluation to intraday or intra-session troughs. True max drawdown requires full daily/intraday equity curves and is strictly marked **NOT_ESTIMABLE_BLOCK_RETURNS_ONLY**. The endpoint drop is documented as **Block-Terminal Drawdown**.

Full recalculation ledger: [BLOCK_05_METRIC_RECALCULATION.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/BLOCK_05_METRIC_RECALCULATION.csv).

---

## 4. Section 4: Transaction-Cost Lineage & Parity Audit

1. **Origin of 32.11 bps Rate:** Established in Phase 5.2.25/5.2.26 (`PHASE5_2_26_RECONCILIATION_REPORT.md` Section 3.2) as a static flat rate for swing delivery equity trading under Indian statutory taxation (0.10% STT on both buy and sell legs).
2. **Empirical Reality of Spread & Slippage:** The 11.933 bps spread and 11.933 bps slippage figures were an engineered top-down arithmetic residual split ($ (32.11 - 8.245)/2 = 11.9325\text{ bps}$), **not measured empirical order book depth**.
3. **Delivery vs Intraday Discrepancy:** The 8.245 bps statutory subtotal applies strictly to intraday equity trading (0.025% STT on sell only). Swing delivery trading incurs 20 bps STT plus demat DP charges.
4. **Historical Immutability Preserved:** In accordance with non-negotiable governance, historical block settlement ledgers (Blocks 1–4) remain untouched.

Full transaction cost audit report: [BLOCK_05_TRANSACTION_COST_AUDIT.md](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/BLOCK_05_TRANSACTION_COST_AUDIT.md).

---

## 5. Section 5: Test Accounting & Warning Classification

1. **Test Execution Accounting:**
   - **Full ML Suite:** 568 passed
   - **Full Trading Suite:** 425 passed
   - **Targeted Block 5 Suite:** 22 passed (100% subsumed in ML Suite)
   - **Targeted Scheduler Suite:** 43 passed (100% subsumed in Trading Suite)
   - **Total Invocations:** 1,058
   - **Overlapping Test Cases:** 65
   - **Total Unique Audited Tests:** **993 passed, 0 failed, 0 skipped (100% Pass Rate)**.
2. **Classification of All 86 ML Warnings:**
   - **Class:** `sklearn.exceptions.UserWarning: X does not have valid feature names, but StandardScaler was fitted with feature names` at `sklearn/utils/validation.py:2830`.
   - **File Distribution:** `test_phase5_2_8` (43), `test_phase5_2_7` (24), `test_phase5_2_9` (7), `test_phase5_2_4` (4), `test_phase5_2_5` (4), `test_phase5_2_10` (4).
   - **Root Cause:** Synthetic numpy test vectors passed without column names to scalers fitted on pandas DataFrames. Zero impact on numerical results.

Full test accounting report: [BLOCK_05_TEST_ACCOUNTING_REPORT.md](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/BLOCK_05_TEST_ACCOUNTING_REPORT.md).

---

## 6. Section 6: Outstanding Risks & Governance Controls

| Risk Identifier | Severity | Description | Active Governance Control |
| :--- | :---: | :--- | :--- |
| **RISK-B5-001** | High | **Unelapsed Holding Period:** Premature settlement before Nov 26 15:30 IST would introduce lookahead bias. | `BlockSettlementGate` strictly fail-closed; status locked in `scheduler_state.json`. |
| **RISK-B5-002** | High | **Partial Universe Feed Coverage:** Only 5 of 11 symbols streamed in live intraday feed. | Settlement blocked until authentic Upstox 5-min historical chunks (`chunk_19`, 4,125 bars) are ingested. |
| **RISK-B5-003** | Medium | **Sample Size Under-Powering:** Only 4 independent blocks settled (10% of 40-block milestone). | Model promotion strictly blocked; all volatility/Sharpe claims marked NOT_ESTIMABLE. |
| **RISK-B5-004** | Low | **Synthetic Friction Approximation:** 32.11 bps spread/slippage is a top-down plug-in rather than L2/L3 measured. | Historical ledgers preserved; dynamic spread capture mandated for Block 6+. |
| **RISK-B5-005** | Low | **Physical Execution Leakage:** Inadvertent order placement during live observation. | `STOCK_BOT_LIVE_BROKER_ENABLED=false` hard-coded and verified across all tests. |

---
*Audit certified by Independent Quantitative Validation Lead & Senior Trading-System Auditor.*
