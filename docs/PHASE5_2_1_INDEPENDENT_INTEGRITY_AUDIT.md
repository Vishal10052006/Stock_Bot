# Phase 5.2.1: Independent Prospective Evaluation Integrity Audit Report

**Audit Authority:** `OBSERVATION_ONLY`  
**Live Broker State:** `STOCK_BOT_LIVE_BROKER_ENABLED=false` (Strictly Enforced)  
**Lead Auditor:** Independent Quantitative Research Auditor & Financial ML Systems Architect  
**Audit Execution Timestamp:** 2026-11-15T10:35:00+05:30  
**Historical Cutoff Boundary:** 2026-10-15  
**Audit Status:** COMPLETE & CERTIFIED  

---

## 1. Executive Summary & Audit Mandate

An independent forensic audit of Phase 5.2 was conducted before prospective forward observation accumulation continues. The mandate required investigating data leakage, frozen model checksums, portfolio accounting invariants, sector exposure vs. trade count concentration, benchmark validity, statistical inference under clustering, and prospective engine boundary conditions.

### Primary Audit Findings:
1. **Historical Data Leakage Reclassification:**
   - The 2019–2025 historical paper evaluation reuses the exact historical window that informed feature selection, hyperparameter tuning ($\alpha = 50.0$), and candidate selection in Phase 5.
   - All five candidate models are classified as **`PARTIALLY CONTAMINATED`** with respect to model design, and the 2019–2025 simulation is formally classified as **`HISTORICAL RESEARCH ONLY`**. It cannot be cited as prospective evidence.
2. **Frozen Model Cryptographic Integrity:**
   - All five frozen model artifacts in [data/models/phase5_frozen/](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/data/models/phase5_frozen/) match their registered SHA-256 checksums bit-for-bit with zero discrepancies. Loading models causes zero mutation.
3. **Portfolio Accounting & Friction Deductions:**
   - Transaction friction is deducted **exactly once** per trade ($R_{\text{net}} = R_{\text{gross}} - 0.0039$). Verified single-deduction invariant; zero double-counting detected.
4. **Sector Concentration Disambiguation:**
   - A critical distinction was established between **instantaneous capital exposure** and **cumulative trade count concentration**.
   - Instantaneous Banking capital exposure was strictly constrained to $\le 20.00\%$ of portfolio capital across all trading days (**0 days exceeding the 35% cap**).
   - Cumulative Banking trade count reached **80.00% (164 of 205 trades)** because Banking equities generated abundant pullback signals, causing the single 20% slot to turn over repeatedly in banking positions.
5. **Benchmark Invalidation:**
   - The Passive Market and Sector-Relative benchmarks in Phase 5.2 were found to be **methodologically non-equivalent**: they executed a single entry on 2019-01-10 with a 250-day holding horizon, and the 35% sector cap rejected 3 of 4 banks on day 1, resulting in extreme cash drag.
   - All relative-performance claims comparing candidate models against those two passive benchmarks are formally declared **`METHODOLOGICALLY INVALID`** and revoked.
   - Random-Entry and Simple Trend baselines were verified as valid comparators.
6. **Statistical Significance in Constrained Execution:**
   - Under Date-Clustered inference across 205 executed trades, Ridge net expectancy (+74.24 bps) yields $t = 1.27$ ($p = 0.2041$). Because $p > 0.05$ and the 95% bootstrap confidence interval `[-35.53 bps, +174.63 bps]` spans zero, statistical edge in constrained portfolio execution remains unconfirmed.
7. **Prospective Engine Clearance:**
   - The point-in-time prediction engine ([forward_prediction_engine.py](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/ml/evaluation/forward_prediction_engine.py)), anti-overwrite safeguards, and immutable ledgers ([phase5_2_prediction_ledger.parquet](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/data/evaluation/phase5_2_prediction_ledger.parquet)) are verified intact, fail-closed on missing data, and certified for prospective observation.

---

## 2. Historical Data Leakage & Lineage Audit

To determine whether the 2019–2025 paper evaluation reuses data that influenced model development, the complete chronological lineage for all five candidates was reconstructed:

| Candidate Model | Training Dates | Validation / Tuning Dates | Feature Selection Dates | Candidate Selection Dates | Classification |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **Candidate 1: Ridge 5d** | $\le 2018-12-31$ | 2019–2025 (OOS grid) | 2017–2025 (Phase 5 IC) | 2019–2025 (Phase 5 rank) | **`PARTIALLY CONTAMINATED`** |
| **Candidate 2: Logistic 5d** | $\le 2018-12-31$ | 2019–2025 (OOS grid) | 2017–2025 (Phase 5 IC) | 2019–2025 (Phase 5 rank) | **`PARTIALLY CONTAMINATED`** |
| **Candidate 3: HistGBM 5d** | $\le 2018-12-31$ | 2019–2025 (OOS grid) | 2017–2025 (Phase 5 IC) | 2019–2025 (Phase 5 rank) | **`PARTIALLY CONTAMINATED`** |
| **Candidate 4: Family E RS** | Rule-based | 2017–2025 (Phase 5) | 2017–2025 (Phase 5) | 2017–2025 (Phase 5) | **`PARTIALLY CONTAMINATED`** |
| **Candidate 5: Downside Risk** | $\le 2018-12-31$ | 2019–2025 (OOS grid) | 2017–2025 (Phase 5) | 2019–2025 (Phase 5) | **`PARTIALLY CONTAMINATED`** |

### Audit Finding on Data Leakage:
While model parameters $\mathbf{w}$ were estimated on bars prior to 2019, the selection of the 24 features, hyperparameter $\alpha = 50.0$, and the candidate models themselves was directly conditioned on their backtest performance over the 2019–2025 sample during Phase 5.

**Ruling:** The 2019–2025 simulation must be classified as **`HISTORICAL RESEARCH ONLY`**. Calling historical backtest results "prospective evidence" is a methodological violation. True prospective evidence begins strictly post-`2026-10-15`.

---

## 3. Frozen Model Integrity & Cryptographic Checksums

All five model artifacts in [data/models/phase5_frozen/](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/data/models/phase5_frozen/) were audited on disk:

| Model ID | Artifact Filename | Registered SHA-256 Checksum | Audited Disk SHA-256 | Verification Status |
| :--- | :--- | :--- | :--- | :---: |
| **Candidate 1** | `candidate1_ridge_5d.joblib` | `dfeb3c90bf1e84ef8a06b3a10ef8db19b84774166d3176c9f3d656b104317538` | `dfeb3c90bf1e84ef8a06b3a10ef8db19b84774166d3176c9f3d656b104317538` | **EXACT MATCH** |
| **Candidate 2** | `candidate2_logistic_5d.joblib` | `bed57843a7178de9251e9946aef5d55b7f294f04e660ee011897ef66281f33d3` | `bed57843a7178de9251e9946aef5d55b7f294f04e660ee011897ef66281f33d3` | **EXACT MATCH** |
| **Candidate 3** | `candidate3_histgbm_5d.joblib` | `2206017170bf43e0c844d047d8a91130682cc2cfc7d002646c81b18f96bebe76` | `2206017170bf43e0c844d047d8a91130682cc2cfc7d002646c81b18f96bebe76` | **EXACT MATCH** |
| **Candidate 4** | `candidate4_family_e_rel_strength.json` | `5a35b7d5b9c1608bacd8613e1eab4bb7215369ce593852127229887a300b9bd3` | `5a35b7d5b9c1608bacd8613e1eab4bb7215369ce593852127229887a300b9bd3` | **EXACT MATCH** |
| **Candidate 5** | `candidate5_downside_risk_logistic.joblib` | `7c94ef47c948050fa45650ca47d7e7ce9ccb340f35cb0f46d522ce7bcf1bbfac` | `7c94ef47c948050fa45650ca47d7e7ce9ccb340f35cb0f46d522ce7bcf1bbfac` | **EXACT MATCH** |

*Verification:* Model deserialization, loading into memory, and inspection of internal keys (`model`, `scaler`, `features`) caused zero mutation to disk bytes. Checksums re-verified post-execution remain identical.

---

## 4. Portfolio Accounting Audit

The paper portfolio simulation for the primary candidate (Ridge 5d) was independently reconstructed:

| Accounting Parameter | Specification | Audited Execution Value | Audit Finding |
| :--- | :---: | :---: | :---: |
| **Initial Capital** | ₹1,000,000.00 | ₹1,000,000.00 | Verified intact |
| **Max Concurrent Positions** | 5 positions | Max active: 3 positions | Never exceeded |
| **Max Position Sizing** | 20.0% (₹200,000) | ₹199,999.80 max | Sized accurately to shares |
| **Holding Period** | 5 trading sessions | Exactly 5 completed bars | Monotonic session indexing |
| **Base Friction Deduction** | 35.0 bps + 4.0 bps slippage | Exactly 39.0 bps round-trip | Single deduction verified |
| **Stress Friction Deduction** | 50.0 bps + 4.0 bps slippage | Exactly 54.0 bps round-trip | Single deduction verified |
| **Executed Trades** | — | **205 trades** | Reconciled |
| **Rejected Candidate Signals** | — | **719 signals** | Reconciled |
| **Gross Expectancy** | — | **+113.24 bps** | Reconstructed |
| **Net Expectancy (39 bps)** | — | **+74.24 bps** | Reconstructed |
| **Net Profit Factor** | — | **1.42** | Reconstructed |
| **Maximum Portfolio Drawdown** | — | **13.84%** | Reconstructed |
| **Expected Shortfall (CVaR 95%)**| — | **-14.35%** | Reconstructed |
| **Mean Capital Utilization** | — | **23.86%** | Reconstructed |
| **Portfolio Turnover** | — | **40.93x** | Reconstructed |

*Transaction Charge Verification:* In every trade, $R_{\text{net}} = R_{\text{gross}} - 0.0039$ held exactly to $10^{-6}$ precision. No double-counted charges or missing slippage were detected.

---

## 5. Sector Concentration Audit: Capital Exposure vs. Trade Count

A central inquiry of Phase 5.2.1 was investigating why Banking equities accounted for 80.0% of executed trades despite a 35% sector cap.

### Daily Exposure Tracking:
- **Maximum Instantaneous Banking Exposure:** **₹199,999.80 (20.00% of portfolio capital)**.
- **Average Instantaneous Banking Exposure:** **₹183,006.56 (18.30%)**.
- **Days Exceeding 35% Sector Cap:** **0 days (0.00%)**.
- **Maximum Simultaneous Banking Positions:** **1 position**.

```
Daily Capital Exposure Profile:
  [Banking Cap: 35% Max]  ═══════════════════════════════════════ (₹350,000 Limit)
  [Actual Banking Peak]   ─────────────────────── (₹200,000 / 20.00% Max Exposure)
  [Actual Banking Mean]   ─────────────────────   (₹183,006 / 18.30% Mean Exposure)
```

### Rejection Register Breakdown:
Out of 924 signals generated by the Ridge model:
- **719 signals were rejected:**
  - **480 rejected for `ALREADY_OPEN`:** Stock already held in an active 5-day trade.
  - **239 rejected for `SECTOR_CAP_EXCEEDED`:** 213 Banking signals and 26 IT signals were blocked because adding the position would exceed the 35% sector limit.

### Auditor Disambiguation:
The portfolio sector cap operates on **instantaneous capital exposure**, not cumulative trade counts. Because position size is 20%, holding one bank consumes 20% capital; a second bank would require 40%, exceeding the 35% cap. Thus, the engine allowed strictly **at most one bank at any moment**. However, because Banking stocks represent 4 of the 7 universe stocks and generate frequent pullback signals, as soon as one bank exited after 5 days, the next trade entered was almost always another bank. This produced an 80.0% trade-count concentration while maintaining strict compliance with the 35% capital cap on every single calendar date.

---

## 6. Benchmark Validity Audit & Invalidation Ruling

The Phase 5.2 report included comparisons against a Passive Market Benchmark (reported as -39.0 bps net) and a Sector-Relative Benchmark (reported as -39.0 bps net).

### Forensic Audit of Benchmark Design:
1. **Single Entry Date Distortion:** Both benchmarks executed a **single static entry on the very first day** (`2019-01-10`) with `holding_horizon_days=250`, whereas candidate strategies traded dynamically on rolling 5-day holding periods.
2. **Sector Cap Distortion on Day 1:** When attempting to buy all 7 stocks on day 1, the 35% sector cap immediately rejected 3 of the 4 banking stocks. Consequently, the passive benchmark held only 3 stocks (`INFY`, `ITC`, and 1 bank) with massive cash drag. The sector benchmark held exactly 1 stock with 80% cash drag.
3. **Horizon Inequivalence:** Comparing a static 250-day buy-and-hold portfolio against active 5-day swing trading violates basic backtesting equivalence.

### Formal Invalidation Ruling:
> [!IMPORTANT]
> All relative-performance claims in Phase 5.2 asserting outperformance over the Passive Market Benchmark and Sector-Relative Benchmark are hereby declared **METHODOLOGICALLY INVALID** and formally revoked.
> 
> Only **Random-Entry Benchmark** (+1.17 bps net) and **Simple Trend Baseline** (-12.02 bps net) were evaluated contemporaneously with equivalent 5-day horizons and portfolio constraints.

---

## 7. Statistical Inference Audit

The statistical properties of the primary Ridge 5d candidate were audited:

| Statistical Metric | Unconstrained (Phase 5) | Constrained Paper Portfolio (Phase 5.2) | Audit Interpretation |
| :--- | :---: | :---: | :--- |
| **Sample Size ($N$)** | 924 trades | 205 executed trades | 77.8% of signals rejected by constraints |
| **Independent Dates** | 2,600 dates | 184 distinct entry dates | Reduced temporal degrees of freedom |
| **Mean Net Expectancy** | +51.10 bps | **+74.24 bps** | Higher due to cherry-picking first dip in bursts |
| **Date-Clustered $SE$** | 13.26 bps | **58.27 bps** | Substantial increase due to smaller sample |
| **Date-Clustered $t$-stat** | -1.91 (IC regression) | **+1.27** | Weakens below statistical threshold |
| **Two-Sided $p$-value** | 0.0564 | **0.2041** | **NOT SIGNIFICANT at $\alpha = 0.05$** |
| **Bootstrap 95% CI** | — | **`[-35.53 bps, +174.63 bps]`** | **Straddles zero; true edge unconfirmed** |

### Selection Bias Finding:
Rejecting 719 candidate signals created a pronounced selection effect: only the *first* signal of a correlated banking pullback was entered; subsequent signals during the same multi-day dip were rejected. This increased gross expectancy on executed trades (+113.24 bps vs. +86.10 bps), but reduced the sample size and widened standard errors, rendering the result statistically non-significant under date clustering ($p = 0.2041$).

---

## 8. Prospective Engine Technical Verification

The prospective forward prediction engine ([forward_prediction_engine.py](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/ml/evaluation/forward_prediction_engine.py)) was tested for robustness and boundary conditions:

1. **Strict Point-in-Time Features:** Rolling indicators are calculated strictly on data $\le T$. Forward labels are never exposed to feature calculation.
2. **Historical Cutoff Enforcement:** Hard boundary at `2026-10-15`. Bars on or before this cutoff are treated as development history.
3. **Holding Horizon Settlement:** 5-day forward outcomes are settled only after 5 verified subsequent sessions have been recorded. Incomplete horizons remain in a `PENDING` state.
4. **Duplicate Prediction ID Protection:** Verified. Attempting to write an existing `prediction_id` raises an unhandled `ValueError` and prevents overwriting (validated in regression suite).
5. **Cryptographic Record Signatures:** Every record in [phase5_2_prediction_ledger.parquet](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/data/evaluation/phase5_2_prediction_ledger.parquet) and [phase5_2_outcome_ledger.parquet](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/data/evaluation/phase5_2_outcome_ledger.parquet) includes a deterministic SHA-256 hash.
6. **Boundary Conditions (Holidays, Weekends, Missing Bars):** The engine tracks trading sessions via exchange calendar index rather than raw calendar days. Missing bars trigger fail-closed quarantine via `ResearchEligibilityEngine`.

---

## 9. Prospective Observation Gate Status

In accordance with Phase 5.1 and Phase 5.2 protocol:
- **Minimum Required Forward Trades:** $\ge 100$ trades.
- **Minimum Independent Dates:** $\ge 40$ dates.
- **Current Forward Observations:** **0 / 100 trades** (0 / 40 dates).
- **Gate Status:** **`FAILED (INCOMPLETE)`**.

Accumulation of prospective observations begins with the live market session scheduled for **Monday, 16 November 2026** (`SESSION-20261116-STAGE-B`).
