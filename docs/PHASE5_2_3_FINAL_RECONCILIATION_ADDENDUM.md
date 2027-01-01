# Phase 5.2.3: Final Reconciliation Closure & Benchmark Statistical Qualification Addendum

**Authority:** `OBSERVATION_ONLY`  
**Live Broker State:** `STOCK_BOT_LIVE_BROKER_ENABLED=false`  
**Auditor:** Independent Quantitative Backtesting Auditor & Systems Risk Architect  
**Audit Timestamp:** 2026-11-15T11:13:00+05:30  
**Phase:** Phase 5.2.3 (Narrow Addendum to Phase 5.2.2)  

---

## 1. Executive Summary & Audit Mandate

Phase 5.2.2 successfully reconciled the portfolio simulation divergence between Phase 5.2 and Phase 5.2.1, proving that the 76-trade delta was 100% attributable to sector-cap enforcement arithmetic (prospective vs. retrospective checks in `ml/evaluation/paper_portfolio.py`).

Phase 5.2.3 performs a narrow, non-destructive audit to address two outstanding technical qualifications:
1. **Trade Difference File Clarification:** Reconcile why [PHASE5_2_2_TRADE_LEVEL_DIFFERENCES.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_2_TRADE_LEVEL_DIFFERENCES.csv) contains 307 rows while the text referenced 154 discordant outcomes (115 original-only and 39 reconstruction-only).
2. **Benchmark Statistical Qualification:** Rigorously evaluate the random-entry benchmark across 1,000 independent simulations, establishing the true empirical distribution of random entries rather than relying on a single random seed (seed 42).
3. **Terminology Correction:** Formalize the statistical boundary between descriptive expectancy differences and certified alpha.

---

## 2. Signal-Level Ledger Audit (307 Rows Reconciled)

### 2.1 Reconciliation of the 307 Rows in `PHASE5_2_2_TRADE_LEVEL_DIFFERENCES.csv`
The audit inspected [PHASE5_2_2_TRADE_LEVEL_DIFFERENCES.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_2_TRADE_LEVEL_DIFFERENCES.csv):
- **Total Rows:** Exactly 307.
- **Unique Signal IDs:** Exactly 307 (`date_symbol`).
- **Duplicate Signal IDs:** Exactly 0.

The Phase 5.2.2 narrative draft mentioned:
> *"The 76-trade divergence between the two simulations consists entirely of 115 original trades dropped due to sector rejection and 39 new trades entered when freed capital became available."*

**Root Cause of the Discrepancy:**
The numbers 115 and 39 ($115 - 39 = 76$, sum 154) were estimated during preliminary drafting of Phase 5.2.2. The exact programmatic decomposition produced by `scripts/run_phase5_2_2_reconciliation.py` across all 924 signals is:
- **Original-Only Executed Signals:** **106** signals (executed in Phase 5.2, rejected in Phase 5.2.1).
- **Reconstruction-Only Executed Signals:** **30** signals (rejected in Phase 5.2, executed in Phase 5.2.1).
- **Net Execution Difference:** $106 - 30 = 76\text{ trades}$ ($281 - 205 = 76$).
- **Discordant Execution Outcomes:** $106 + 30 = 136\text{ signals}$.

The diff file `PHASE5_2_2_TRADE_LEVEL_DIFFERENCES.csv` recorded signals where:
```python
if o.get('status') != s.get('status') or o.get('reason') != s.get('reason'):
```
Thus, the file captures **both**:
1. **Discordant Execution Status (136 signals):** Where execution status differed (`EXECUTED` in one run, `REJECTED` in the other).
2. **Discordant Rejection Reasons (171 signals):** Where the signal was `REJECTED` in both runs, but the logged rejection reason differed due to cascading downstream portfolio state changes:
   - `SECTOR_CAP_EXCEEDED` (Phase 5.2) vs. `ALREADY_OPEN` (Phase 5.2.1): 161 signals.
   - `MAX_CONCURRENT_POSITIONS_REACHED` (Phase 5.2) vs. `ALREADY_OPEN` (Phase 5.2.1): 4 signals.
   - `MAX_CONCURRENT_POSITIONS_REACHED` (Phase 5.2) vs. `SECTOR_CAP_EXCEEDED` (Phase 5.2.1): 4 signals.
   - `ALREADY_OPEN` (Phase 5.2) vs. `SECTOR_CAP_EXCEEDED` (Phase 5.2.1): 2 signals.

$$\text{Total Diff Rows} = 136 \text{ (status diff)} + 171 \text{ (reason diff)} = 307 \text{ rows}$$

### 2.2 Exhaustive 924-Signal Partition
Every single one of the 924 candidate signals is accounted for exactly once:

| Category | Signal Count | Description |
| :--- | :---: | :--- |
| **Concordant Executed** | 175 | Executed in both runs (`ACCEPTED` in both) |
| **Concordant Rejected** | 442 | Rejected in both runs with identical reason |
| **Discordant Execution: Orig Only** | 106 | Executed in Phase 5.2, Rejected in Phase 5.2.1 |
| **Discordant Execution: Strict Only**| 30 | Rejected in Phase 5.2, Executed in Phase 5.2.1 |
| **Discordant Rejection Reason** | 171 | Rejected in both runs, but rejection reason shifted |
| **Total Evaluated Signals** | **924** | **175 + 442 + 106 + 30 + 171 = 924 (100% Reconciled)** |

Zero records were removed, altered, or fabricated. The complete audit is recorded in [PHASE5_2_3_SIGNAL_LEDGER_AUDIT.json](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_3_SIGNAL_LEDGER_AUDIT.json).

---

## 3. Random Benchmark Statistical Qualification (1,000 Simulations)

### 3.1 Limitation of Single-Seed Benchmarking
Phase 5.2.2 audited the random entry benchmark at fixed `seed=42`, reporting:
- Trades: 207
- Net Expectancy: -7.41 bps
- Descriptive difference vs Ridge (+74.24 bps): **+81.65 bps**

Evaluating a single seed can lead to sample selection bias. To evaluate whether this difference is robust or an artifact of a low random draw, an exhaustive **1,000-iteration Monte Carlo simulation** was conducted using seeds 0 through 999 under identical portfolio constraints (candidate universe, 5-day horizon, 5 max positions, 20% max size, 35% sector cap, 39 bps friction).

### 3.2 Empirical Distribution Results ($N=1,000$)

| Metric | Random Entry Distribution ($N=1,000$) | Candidate 1 (Ridge 5d) | Descriptive Comparison |
| :--- | :---: | :---: | :---: |
| **Mean Net Expectancy** | **+32.57 bps** | **+74.24 bps** | **+41.67 bps over random mean** |
| **Median Net Expectancy**| **+32.50 bps** | +74.24 bps | +41.74 bps over random median |
| **Standard Deviation** | **21.16 bps** | — | — |
| **95% Empirical Interval**| **[-7.16, +73.50] bps** | +74.24 bps | Just outside upper 95% bound |
| **Minimum Expectancy** | -31.85 bps | — | — |
| **Maximum Expectancy** | +98.42 bps | — | — |
| **Mean Trade Count** | 209.9 trades (range: 201–221) | 205 trades | Fully comparable sample size |
| **Ridge Percentile** | **97.60%** | — | Exceeds 97.6% of random runs |
| **Empirical $p$-value** | **$p = 0.0240$ (2.40%)** | — | 24 out of 1,000 runs $\ge$ Ridge |

### 3.3 Diagnostic of Seed 42
- Seed 42 resulted in **-7.41 bps**, which falls at the **2.4th percentile** of the random distribution (an extreme lower-tail outlier).
- Comparing Ridge against seed 42 yielded an inflated descriptive spread of **+81.65 bps**.
- Comparing Ridge against the true empirical mean of random entries (+32.57 bps) yields a spread of **+41.67 bps**.
- Because Indian equity markets experienced a structural upward drift over 2019–2025, random 5-day holding periods had a positive expected net return (+32.57 bps) despite 39 bps friction.

---

## 4. Terminology Correction & Statistical Boundary

To prevent misinterpretation of historical simulation results, the following definitions are established:

1. **Descriptive Expectancy Difference:**
   The sample arithmetic difference between average trade returns in backtest simulations ($\bar{R}_{\text{model}} - \bar{R}_{\text{benchmark}}$). The observed spread (+41.67 bps over random mean; +81.65 bps over seed 42) is purely a descriptive historical statistic.
2. **Incremental Gross Return:**
   The difference in unadjusted asset price movements over the 5-day holding horizon prior to friction deductions.
3. **Incremental Net Return:**
   The difference in realized returns after exact deduction of transaction friction (39 bps base, 54 bps stress).
4. **Statistically Established Alpha:**
   A rigorously estimated parameter $\hat{\alpha}$ from an orthogonalized asset pricing factor model that satisfies:
   - Control for known risk premiums (market, momentum, size, sector).
   - Clustered standard errors robust to cross-sectional correlation and serial autocorrelation.
   - Adjustments for multiple hypothesis testing (e.g., Benjamini-Hochberg FDR) across all tested signals and parameter variations.
   - Verification on pristine, untouched out-of-sample data.

**Formal Qualification:**
Neither the +81.65 bps spread against seed 42 nor the +41.67 bps spread against the 1,000-run random mean constitutes statistically established alpha. The 2019–2025 backtest period represents consumed development history. Rigorous validation requires forward prospective accumulation on new daily sessions post-2026-10-15.

---

## 5. Summary of Addendum Invariants

1. All 924 signals are accounted for with mathematical exactness in [PHASE5_2_3_SIGNAL_LEDGER_AUDIT.json](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_3_SIGNAL_LEDGER_AUDIT.json).
2. The random distribution is fully characterized across 1,000 runs in [PHASE5_2_3_RANDOM_BENCHMARK_DISTRIBUTION.json](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_3_RANDOM_BENCHMARK_DISTRIBUTION.json).
3. Previous Phase 5.2 and Phase 5.2.2 reports remain intact and unmodified.
