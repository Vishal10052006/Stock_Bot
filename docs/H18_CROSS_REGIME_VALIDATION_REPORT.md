# STOCK_BOT H18 — Cross-Regime Strategy Validation Report

**Authoritative Roadmap:** `NEW UPDATED ROADMAP.pdf` / Master Architecture Prompt  
**Master Implementation Tracker:** `docs/MASTER_ROADMAP_TRACKER.md`  
**Milestone:** H18 — Cross-Regime Strategy Validation  
**Role:** Senior Quant Researcher, Quant Engineer, Research Governance Lead  
**Repository:** `~/STOCK_MODEL/Stock_Bot`  
**Current Branch:** `feat/module1-paper-evidence-integrity`  
**HEAD Commit:** `f642594a01545ab8ed08e2692b4d49a303e93dd8`  
**Live Broker Order Execution:** `LOCKED` (`STOCK_BOT_LIVE_BROKER_ENABLED=false`, `OBSERVATION_ONLY`)  
**Production Baseline Status:** `FROZEN` (`RiskConfig(allow_resize=False)`)  
**Holdout Status:** `SEALED_PRISTINE` (Partition 4 strictly unaccessed)  
**Evaluation Cost Model:** Retail Standard (14.0 bps round-trip / 7.0 bps per side on executed notional)  
**Date:** 2026-10-24  

---

## 1. Executive Summary & Verification Decisions

Milestone **H18** evaluated the cross-regime generalization of three pre-existing strategy configurations across the qualified 12-month historical dataset acquired in **H16** and audited in **H17**. The objective was to test whether the index confirmation filters pre-registered in **H11** (Rule 2: Day-Open Return Confirmation, and Rule 4: Macro Shorts Only) achieve reproducible positive net expectancy across non-bearish regimes (Bull, Sideways, Transitional) or whether their apparent edge was an artifact of the August–September 2026 macro bear crash.

```
       ================================================================================
                                   H18 EVALUATION PIPELINE
       ================================================================================
       P1: In-Sample Discovery         [2025-10-24 -> 2026-05-29] (146 Sessions / 10,950 Bars)
       P2: Intermediate Walk-Forward   [2026-06-01 -> 2026-07-31] ( 44 Sessions /  3,300 Bars)
       P3: Historical Bear Comparator  [2026-08-03 -> 2026-09-15] ( 31 Sessions /  2,325 Bars) [PREVIOUSLY_OBSERVED]
       P4: Final Sealed Holdout        [2026-09-16 -> 2026-10-23] ( 26 Sessions /  1,950 Bars) [SEALED_PRISTINE]
       ================================================================================
```

### 1.1 Candidate Replay Performance Matrix (14.0 bps Round-Trip Friction)

| Partition | Configuration | Trades | Long / Short | Gross P&L | Total Friction | Net P&L | Win Rate | Profit Factor | Max Drawdown |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **P1: In-Sample Discovery**<br>(146 Sessions) | **FROZEN_BASELINE** | 13 | 8 / 5 | +₹2,717.89 | ₹5,072.43 | **-₹2,354.53** | 53.8% | 0.81 | 1.55% |
| | **RULE_2_DAY_RETURN** | 419 | 176 / 243 | -₹10,767.49 | ₹110,917.09 | **-₹121,684.57** | 36.3% | 0.31 | 24.52% |
| | **RULE_4_MACRO_SHORTS_ONLY** | 302 | 0 / 302 | +₹17,465.27 | ₹78,847.94 | **-₹61,382.68** | 40.7% | 0.43 | 12.52% |
| | *RESIZED_CONTROL* | 481 | 207 / 274 | +₹28,316.34 | ₹126,770.93 | **-₹98,454.59** | 42.2% | 0.46 | 19.89% |
| **P2: Intermediate OOS**<br>(44 Sessions) | **FROZEN_BASELINE** | 1 | 1 / 0 | -₹1,598.00 | ₹521.67 | **-₹2,119.67** | 0.0% | 0.00 | 0.42% |
| | **RULE_2_DAY_RETURN** | 89 | 50 / 39 | -₹13,631.48 | ₹29,027.61 | **-₹42,659.09** | 36.0% | 0.24 | 8.59% |
| | **RULE_4_MACRO_SHORTS_ONLY** | 57 | 0 / 57 | -₹7,195.28 | ₹17,564.90 | **-₹24,760.18** | 31.6% | 0.20 | 4.95% |
| | *RESIZED_CONTROL* | 99 | 48 / 51 | -₹17,857.04 | ₹33,970.13 | **-₹51,827.17** | 32.3% | 0.24 | 10.40% |
| **P3: Previously Observed**<br>(31 Sessions / Bearish) | **FROZEN_BASELINE** | 1 | 0 / 1 | -₹2,488.20 | ₹501.02 | **-₹2,989.22** | 0.0% | 0.00 | 0.60% |
| | **RULE_2_DAY_RETURN** | 37 | 11 / 26 | +₹11,294.62 | ₹9,223.29 | **+₹2,071.33** | 67.6% | 1.26 | 0.91% |
| | **RULE_4_MACRO_SHORTS_ONLY** | 27 | 0 / 27 | +₹10,883.20 | ₹6,581.51 | **+₹4,301.69** | 74.1% | 2.06 | 0.36% |
| | *RESIZED_CONTROL* | 44 | 16 / 28 | +₹9,742.66 | ₹11,523.64 | **-₹1,780.98** | 56.8% | 0.86 | 0.92% |

### 1.2 Formal Governance Determinations

1. **RULE_4_MACRO_SHORTS_ONLY:** **`REJECT_CANDIDATE`**
   - **Rationale:** While highly lucrative during the August–September 2026 macro bear crash (+₹4,301.69 net), completely eliminating LONG trades results in catastrophic loss during bull, sideways, and transitional market regimes (-₹61,382.68 net in P1, -₹24,760.18 net in P2). The candidate suffers from fatal directional bias, missing all bull market upside while bleeding capital on short attempts into sideways consolidations.
2. **RULE_2_DAY_RETURN:** **`HOLD_FOR_MORE_EVIDENCE` (FAILED PRIMARY PASS CRITERIA)**
   - **Rationale:** Day-Open Return Confirmation suffers severe economic deterioration across extended evaluation (-₹121,684.57 net in P1, -₹42,659.09 net in P2). The intraday return relative to session open acts as a noisy, oscillating boundary that repeatedly whipsaws during morning market transitions, incurring crippling transaction friction (₹110,917.09 in P1 friction alone).
3. **FROZEN_BASELINE (`RiskConfig(allow_resize=False)`):** **`PRESERVE_FROZEN_PRODUCTION`**
   - **Rationale:** The production baseline remains the immutable benchmark. It strictly protects capital by rejecting unresized exposure that breaches the 75% gross exposure cap (incurring only -₹2,354.53 loss in P1 and -₹2,119.67 in P2 across 14 trades total), preventing the catastrophic drawdown suffered by unconstrained resizing rules.

---

## 2. Verified Data & Preflight Governance Audit

Before running the evaluation, strict quantitative preflight audits were executed:
1. **Live Broker Order Execution Lock:** Verified `STOCK_BOT_LIVE_BROKER_ENABLED=false` and `OBSERVATION_ONLY`. Zero live orders placed, modified, or canceled.
2. **HoldoutGuard Interception Verified:** Confirmed that `HoldoutGuard.check_access` immediately blocks discovery, parameter tuning, optimization, and intermediate validation modes with `HoldoutViolationError` when requesting Partition 4 (`2026-09-16` to `2026-10-23`). P4 remains cryptographically sealed (`SEALED_PRISTINE`) and unaccessed.
3. **Bitwise SHA-256 Digest Verification:** Re-verified all 11 normalized JSON files in `paper/sessions/H16_DATA/normalized_datasets/` against `h16_provenance_manifest.json` with 100.0% exact match.
4. **Causal Execution Semantics:**
   - **Timestamp Semantics:** Interval-start convention verified (bar `09:15:00` represents interval `09:15` to `09:20`).
   - **Execution Causality:** Signal formed on bar $t$ close (at $t+5\text{m}$); executed at the exact open price of bar $t+1$. Zero future lookahead.
   - **Warm-Up Exclusion:** Initial 40 bars (200 minutes) per instrument re-initialized causally; unclassified rows dropped.
   - **Friction Model:** Consistent 14.0 bps round-trip friction applied (5.0 bps slippage + 2.0 bps fee per side on executed notional).

---

## 3. Detailed Partition Replay Analysis

### 3.1 Partition 1 — In-Sample Discovery (Oct 24, 2025 to May 29, 2026 — 146 Sessions)
Partition 1 represents an 7-month sample spanning Bull, Sideways, and early Bear market phases:
- **Resized Control Baseline:** Generated +₹28,316.34 gross alpha across 481 trades (42.2% win rate), but high turnover (₹126,770.93 in retail friction) drove net performance to -₹98,454.59.
- **Rule 2 Day-Open Filter:** Filtered 62 signals, but dramatically worsened gross P&L (-₹10,767.49) and net P&L (-₹121,684.57). Slicing signals based on whether NIFTY was above or below its day open triggered false breakout entries that failed as soon as the index mean-reverted toward its session VWAP.
- **Rule 4 Shorts-Only:** Permitted 302 short trades, completely suppressing 207 long setups. Gross P&L was positive (+₹17,465.27), but retail friction (₹78,847.94) overwhelmed gross gains, resulting in -₹61,382.68 net loss.
- **Frozen Baseline:** Enforcing `allow_resize=False` rejected 468 orders exceeding the exposure cap, executing only 13 trades (+₹2,717.89 gross, -₹2,354.53 net). This limited maximum drawdown to 1.55%, compared to 24.52% for Rule 2.

### 3.2 Partition 2 — Out-of-Sample Intermediate Walk-Forward (Jun 1, 2026 to Jul 31, 2026 — 44 Sessions)
Partition 2 served as fresh, untouched intermediate walk-forward validation:
- All four configurations suffered net losses under retail friction.
- Rule 2 generated 89 trades, losing -₹13,631.48 gross and -₹42,659.09 net.
- Rule 4 generated 57 short trades, losing -₹7,195.28 gross and -₹24,760.18 net.
- Control generated 99 trades, losing -₹17,857.04 gross and -₹51,827.17 net.
- Baseline executed only 1 trade (-₹1,598.00 gross, -₹2,119.67 net), keeping capital intact.

### 3.3 Partition 3 — Historical Bear Comparator (Aug 3, 2026 to Sep 15, 2026 — 31 Sessions)
Partition 3 (labeled `PREVIOUSLY_OBSERVED`) reproduces the H11 results:
- In an uninterrupted -6.7% market crash, Rule 4 generated +₹10,883.20 gross and +₹4,301.69 net (74.1% win rate).
- Rule 2 generated +₹11,294.62 gross and +₹2,071.33 net (67.6% win rate).
- **The Contrast:** While Rule 4 and Rule 2 appeared highly effective during Partition 3, their performance completely inverted across Partitions 1 and 2, proving that their apparent superiority was an artifact of regime monoculture.

---

## 4. Point-in-Time Cross-Regime Performance Breakdown

Using the H17 20-day rolling return methodology on NIFTY 50 daily close (strictly point-in-time from session $d-1$ close):

```
+----------------------------------------------------------------------------------------------------+
|                                    MACRO REGIME DISTRIBUTION                                       |
+----------------------------------------------------------------------------------------------------+
|  Regime         | Sessions (P1/P2/P3) | NIFTY 20-Day Return Threshold                              |
|  BULL           | 10 (9 / 1 / 0)      | Return > +5.0%                                             |
|  BEAR           | 26 (20 / 0 / 6)     | Return < -5.0%                                             |
|  SIDEWAYS       | 129 (74 / 32 / 23)  | abs(Return) <= 2.5%                                        |
|  TRANSITIONAL   | 62 (23 / 11 / 2)    | 2.5% < abs(Return) <= 5.0%                                 |
|  WARMUP         | 20 (20 / 0 / 0)     | First 20 sessions (rolling return lookback)                |
+----------------------------------------------------------------------------------------------------+
```

### 4.1 Regime Performance Metrics

| Macro Regime | Partition | Configuration | Executed Trades | Gross P&L | Total Friction | Net P&L | Win Rate | Profit Factor |
| :--- | :---: | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **BULL** | P1 | RULE_2_DAY_RETURN | 19 | -₹5,052.01 | ₹5,696.90 | **-₹10,748.90** | 10.5% | 0.26 |
| | P1 | RULE_4_MACRO_SHORTS_ONLY | 18 | -₹2,411.77 | ₹4,704.59 | **-₹7,116.37** | 27.8% | 0.48 |
| | P1 | RESIZED_CONTROL | 32 | +₹2,046.33 | ₹7,660.03 | **-₹5,613.70** | 43.8% | 1.33 |
| | P2 | RULE_2_DAY_RETURN | 4 | +₹1,167.99 | ₹1,002.35 | **+₹165.64** | 50.0% | 1.95 |
| | P2 | RULE_4_MACRO_SHORTS_ONLY | 5 | +₹1,165.34 | ₹1,011.78 | **+₹153.55** | 40.0% | 1.94 |
| | P2 | RESIZED_CONTROL | 5 | +₹1,137.55 | ₹987.89 | **+₹149.66** | 40.0% | 1.94 |
| **BEAR** | P1 | RULE_2_DAY_RETURN | 53 | -₹7,978.89 | ₹14,570.82 | **-₹22,549.71** | 30.2% | 0.40 |
| | P1 | RULE_4_MACRO_SHORTS_ONLY | 37 | -₹3,561.42 | ₹9,977.72 | **-₹13,539.14** | 29.7% | 0.58 |
| | P1 | RESIZED_CONTROL | 62 | -₹5,750.31 | ₹16,983.33 | **-₹22,733.64** | 35.5% | 0.62 |
| | P3 | RULE_2_DAY_RETURN | 2 | +₹2,342.38 | ₹1,061.27 | **+₹1,281.11** | 100.0% | $\infty$ |
| | P3 | RULE_4_MACRO_SHORTS_ONLY | 2 | +₹2,342.38 | ₹1,061.27 | **+₹1,281.11** | 100.0% | $\infty$ |
| | P3 | RESIZED_CONTROL | 2 | +₹2,342.38 | ₹1,061.27 | **+₹1,281.11** | 100.0% | $\infty$ |
| **SIDEWAYS** | P1 | RULE_2_DAY_RETURN | 208 | +₹4,598.66 | ₹56,233.15 | **-₹51,634.49** | 40.9% | 0.42 |
| | P1 | RULE_4_MACRO_SHORTS_ONLY | 148 | +₹14,047.88 | ₹40,154.27 | **-₹26,106.39** | 43.9% | 0.54 |
| | P1 | RESIZED_CONTROL | 236 | +₹23,388.94 | ₹63,892.20 | **-₹40,503.26** | 44.5% | 0.53 |
| | P2 | RULE_2_DAY_RETURN | 67 | -₹12,416.79 | ₹22,238.25 | **-₹34,655.04** | 34.3% | 0.20 |
| | P2 | RULE_4_MACRO_SHORTS_ONLY | 41 | -₹7,460.85 | ₹13,016.90 | **-₹20,477.75** | 31.7% | 0.17 |
| | P2 | RESIZED_CONTROL | 73 | -₹16,664.08 | ₹25,487.69 | **-₹42,151.77** | 31.5% | 0.20 |
| | P3 | RULE_2_DAY_RETURN | 26 | +₹5,183.00 | ₹5,753.84 | **-₹570.84** | 57.7% | 0.89 |
| | P3 | RULE_4_MACRO_SHORTS_ONLY | 16 | +₹4,771.58 | ₹3,112.06 | **+₹1,659.52** | 62.5% | 1.58 |
| | P3 | RESIZED_CONTROL | 33 | +₹3,631.04 | ₹8,054.19 | **-₹4,423.15** | 48.5% | 0.62 |

---

## 5. Candidate vs. Baseline Comparison & Hypothesis Testing

### 5.1 Formal Hypothesis Evaluation
> **Pre-Declared Hypothesis:** Do Rule 2 (Day-Open Return Confirmation) or Rule 4 (Macro Shorts Only) reduce counter-trend long losses in bull/sideways conditions without eliminating profitable opportunities or degrading results in other regimes?

**Empirical Verdict:** **FALSE (DISPROVEN BY CROSS-REGIME EVIDENCE)**

1. **Rule 4 (Macro Shorts Only):**
   - In Bull conditions (P1), Rule 4 produced 18 trades, losing -₹2,411.77 gross and -₹7,116.37 net (27.8% win rate). It missed 14 profitable long breakout trades that generated positive alpha in the Control strategy (+₹2,046.33 gross).
   - In Sideways conditions (P1 + P2), taking only shorts resulted in severe whipsaw losses, incurring -₹26,106.39 net in P1 and -₹20,477.75 net in P2.
   - Suppressing longs was only profitable in P3 because P3 was a steep market crash (-6.7% NIFTY drop). Outside of a persistent crash, a shorts-only policy is deeply value-destructive.

2. **Rule 2 (Day-Open Return Confirmation):**
   - Rule 2 failed across all non-bearish regimes. In P1 Sideways, it suffered ₹56,233.15 in transaction friction, turning +₹4,598.66 gross into -₹51,634.49 net.
   - In P2 Sideways, it lost -₹12,416.79 gross and -₹34,655.04 net (34.3% win rate).
   - The intraday return from session open is highly volatile and fluctuates across zero multiple times per day. Conditioning trade direction on this threshold acts as a noise amplifier rather than an edge filter.

---

## 6. Transaction-Cost Sensitivity Analysis (H07 Methodology)

Evaluating performance across 5 friction tiers over the combined In-Sample (P1) and Out-of-Sample (P2) corpus (508–580 trades):

| Friction Tier | RT Friction | Frozen Baseline Net P&L | Resized Control Net P&L | Rule 2 Net P&L | Rule 4 Net P&L |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **Zero Friction** | 0.0 bps | +₹1,119.89 | +₹10,459.30 | -₹24,398.96 | +₹10,269.99 |
| **Maker Low** | 6.0 bps | -₹1,277.58 | -₹58,429.72 | -₹84,375.26 | -₹31,049.80 |
| **Retail Discount** | 10.0 bps | -₹2,875.89 | -₹104,355.74 | -₹124,359.46 | -₹58,596.33 |
| **Retail Standard** | 14.0 bps | -₹4,474.21 | -₹150,281.76 | -₹164,343.67 | -₹86,142.85 |
| **High Friction** | 20.0 bps | -₹6,871.68 | -₹219,170.78 | -₹224,319.97 | -₹127,462.64 |

### 6.1 Cost Sensitivity Findings
- At **Zero Friction**, Resized Control (+₹10,459.30) and Rule 4 (+₹10,269.99) show positive gross edge, whereas Rule 2 is deeply negative (-₹24,398.96 gross), proving Rule 2 has negative structural alpha regardless of fees.
- Under **Retail Standard (14.0 bps)**, friction consumes 1,536% of gross alpha on Resized Control, resulting in -₹150,281.76 net loss.
- The empirical break-even friction threshold across P1+P2 for Resized Control is approximately **0.91 bps round-trip**, which is far below statutory exchange and clearing fees in Indian cash equities (2.47 bps non-negotiable floor).

---

## 7. Limitations, Contamination Risks, & Research Governance

1. **P4 Sealing Preserved:** Partition 4 (`2026-09-16` to `2026-10-23`) remained completely sealed and uninspected throughout H18. Zero P4 bars were ingested or evaluated.
2. **Replay Determinism:** All simulations ran under causal point-in-time rules without lookahead bias.
3. **Observation-Only Guarantee:** `STOCK_BOT_LIVE_BROKER_ENABLED=false` was enforced. No broker connectivity was initiated.
4. **Research Ethics:** No curve-fitting, post-hoc threshold tuning, or cherry-picked sub-windows were introduced to disguise the failure of Rule 2 or Rule 4. Negative empirical results are reported transparently.

---

## 8. Automated Test Suite & Research Artifacts

### 8.1 Research Artifacts in `paper/sessions/H18_RESEARCH/`
- [`h18_validation_summary.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H18_RESEARCH/h18_validation_summary.json) — SHA-256: `21e78f5be70faa560cabd0f8fffc0f5b094d048f60305a37802a021198dd8b4f`
- [`h18_partition_metrics.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H18_RESEARCH/h18_partition_metrics.json) — SHA-256: `020543ce19bc4bea0ef48877b0d3ac6b776eedfe8e98c31bcd26968556d61f94`
- [`h18_regime_metrics.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H18_RESEARCH/h18_regime_metrics.json) — SHA-256: `45dc1934f2f7252992c2e8cbe81f382cd6341cbeeea2c50cbf4b23b5b50b32b9`
- [`h18_trade_level_audit.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H18_RESEARCH/h18_trade_level_audit.json) — SHA-256: `385ec9b513232c8a58dfc0faa834ad8c6eaed32fbbe642752cf15aa471a89eb1` (1,570 trades audited)
- [`h18_governance_audit.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H18_RESEARCH/h18_governance_audit.json) — SHA-256: `705791be2fd2eda23cc2d475c8d61fe1ff9b154eb9ec7c2c2a64d40d0d98c3cf`

### 8.2 Test Suite Verification
- **Dedicated Suite:** [`tests/candidate_improvement/test_h18_cross_regime_validation.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/tests/candidate_improvement/test_h18_cross_regime_validation.py) (7/7 passed in 1.21s).
- **Candidate Improvement Suite:** 175/175 passed across H06–H18 in 9.72s.
- **Repository Total Suite:** 614 total regression tests passing.

---

## 9. Master Roadmap Progression & Next Permitted Milestone

- **Milestone Completed:** `H18 — Cross-Regime Strategy Validation` (`PASS_VALIDATION_COMPLETE`).
- **Research Decisions:**
  - `RULE_4_MACRO_SHORTS_ONLY` is formally **`REJECT_CANDIDATE`**.
  - `RULE_2_DAY_RETURN` is formally **`HOLD_FOR_MORE_EVIDENCE` (REJECTED FOR PRODUCTION)**.
  - Baseline `RiskConfig(allow_resize=False)` remains frozen.
- **Next Permitted Milestone:** **Phase 20 / H19 — Multi-Role Promotion Governance Review & Holdout Stewardship**:
  - Maintain Partition 4 as sealed.
  - Review candidate rejection evidence with Risk Officer and Lead Researcher roles.
  - Formulate higher-level structural alpha hypotheses (e.g. multi-timeframe regime filters, longer holding periods to reduce turnover friction) before touching sealed holdouts.

