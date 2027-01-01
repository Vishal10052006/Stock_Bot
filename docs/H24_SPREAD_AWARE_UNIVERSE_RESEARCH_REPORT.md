# STOCK_BOT H24 — Spread-Aware High-Beta Instrument Selection Research Report

**Roles:** Senior Quant Researcher, Quant Engineer, Independent Risk Reviewer  
**Date:** 2026-10-25  
**Status:** `FALSIFIED`  
**Repository:** `~/STOCK_MODEL/Stock_Bot`  
**Milestone:** H24  
**Hypothesis:** `H-R4_SPREAD_AWARE_HIGH_BETA_SELECTION`  
**Research Partition:** Partition 1 Discovery Only (`P1_IN_SAMPLE_DISCOVERY`, 146 sessions: `2025-10-24` to `2026-05-29`)  
**Modes & Invariants:** `STOCK_BOT_LIVE_BROKER_ENABLED=false` | `OBSERVATION_ONLY` | Production Baseline Frozen (`RiskConfig(allow_resize=False)`) | Partition 4 Holdout `SEALED_PRISTINE`

---

## Executive Summary

Milestone H24 evaluated hypothesis **`H-R4_SPREAD_AWARE_HIGH_BETA_SELECTION`**: whether point-in-time instrument selection based on liquidity and volatility expansion characteristics can overcome the transaction friction hurdle (14.0 bps round-trip friction) and generate positive net trade expectancy on **Partition 1 Discovery** (146 trading sessions, 10 equities, 109,100 strategy-ready rows).

The pre-registered hypothesis specified:
- **Primary Metric**: Net Expectancy $\ge +10.0$ bps of turnover after 14.0 bps RT friction, with Breakeven Friction Rate $\ge 5.0$ bps RT, Net P&L $> 0$, and minimum trade count $\ge 40$.
- **Falsification Threshold**: Breakeven Friction Rate $< 2.47$ bps RT (the statutory Indian equity cash market floor), OR total Net P&L remains negative, OR Net Expectancy remains negative.

### Empirical Verdict: **`FALSIFIED`**

Every tested instrument-selection candidate remained deeply unprofitable net of transaction friction, with breakeven friction rates falling strictly below the statutory floor:

1. **Primary Candidate (`H24_V1_VOL_RVOL_EXPANSION`)**:
   - **Selection Rule**: Filter to setups where bar-level $\text{ATR}_{14} / \text{Price} \ge 0.15\%$ and $\text{RVOL}_{20} \ge 1.20$.
   - **Trade Count**: Reduced from 481 to 418 trades (only $-13.1\%$ reduction).
   - **Gross Alpha Collapse**: Gross P&L dropped by **$84.1\%$** (from $+₹28,316.34$ down to $+₹4,512.47$), as the volume filter filtered out major momentum extensions on large-cap names while retaining choppy intraday spikes.
   - **Friction**: Transaction friction remained extreme at **$₹117,526.44$**.
   - **Net P&L**: **$-₹113,013.97$** (deteriorated by $-₹14,559.38$ relative to Resized Control).
   - **Breakeven Friction Rate**: **0.27 bps RT**, which is nearly a full order of magnitude below the statutory $2.47$ bps floor.
   - **Net Expectancy**: **$-6.73$ bps** of turnover.
   - **Verdict**: **`FALSIFIED`**.

2. **Top-5 Trailing Beta Candidate (`H24_V2_TOP5_TRAILING_BETA`)**:
   - Ranked universe daily by trailing 20-day beta vs NIFTY 50 (lagged 1 session).
   - Executed 335 trades; gross alpha was $+₹17,201.59$; friction was $₹104,628.84$.
   - Net P&L was **$-₹87,427.26$** (Breakeven: **1.15 bps RT**, Net Expectancy: **$-5.85$ bps**). Verdict: `FALSIFIED`.

3. **Top-5 Trailing Volatility Candidate (`H24_V3_TOP5_TRAILING_VOLATILITY`)**:
   - Ranked universe daily by trailing 20-day realized volatility (lagged 1 session).
   - Executed 345 trades; gross alpha collapsed to $+₹1,953.45$; friction was $₹102,371.87$.
   - Net P&L was **$-₹100,418.42$** (Breakeven: **0.13 bps RT**, Net Expectancy: **$-6.87$ bps**). Verdict: `FALSIFIED`.

4. **Ablation & Sensitivity Variants (`H24_V4_ATR_EXPANSION_ONLY` & `H24_V5_BETA_GE_1_0`)**:
   - `H24_V4` (ATR $\ge 0.15\%$): 451 trades, Gross $+₹21,283.93$, Net **$-₹103,434.90$**, Breakeven: **1.19 bps RT**.
   - `H24_V5` (Beta $\ge 1.0$): 317 trades, Gross $+₹24,623.11$, Net **$-₹76,037.54$**, Breakeven: **1.71 bps RT**.

---

## 1. Data Availability & Bid-Ask Spread Audit

In accordance with Section 1 of the H24 specification, an audit of historical spread observations was performed:
- **Historical Dataset**: 5-minute qualified historical dataset from Upstox API v3 (`paper/sessions/H16_DATA/normalized_datasets/`).
- **Raw Schema**: `['timestamp', 'open', 'high', 'low', 'close', 'volume']`.
- **Genuine Bid-Ask Quotes**: **100% missing / unavailable**. No Level 1 top-of-book quotes, Level 2 order book depth, or tick-level bid/ask timestamps exist in the qualified historical corpus.
- **Evaluation Mode**: Conducted strictly as a **clearly labelled proxy-based research experiment**. All liquidity and volatility features (`atr_normalized`, `rvol_20`, trailing beta, trailing realized volatility) are derived exclusively from completed 5-minute OHLCV candles and lagged daily close returns.
- **Double-Counting Safeguard**: Execution friction was maintained at the statutory standard of 14.0 bps RT (5.0 bps slippage + 2.0 bps fee per side) without artificial synthetic spread markups.

---

## 2. Replay Matrix & Performance Metrics

Evaluated on Partition 1 Discovery (146 sessions, 10 symbols, 109,100 rows) under 14.0 bps round-trip friction:

| Configuration | Selection Logic | Trades | Gross P&L (₹) | Friction (₹) | Net P&L (₹) | Net PF | Net Exp (bps) | Breakeven (bps) | Verdict |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **FROZEN_BASELINE** | All 10 symbols (`allow_resize=False`) | 13 | +2,717.89 | 5,072.43 | -2,354.53 | 0.8100 | -3.25 | 3.75 | `CONTROL` |
| **RESIZED_CONTROL** | All 10 symbols (`allow_resize=True`) | 481 | +28,316.34 | 126,770.93 | -98,454.59 | 0.4616 | -5.44 | 1.56 | `CONTROL` |
| **H24_V1_VOL_RVOL** | ATR/Price $\ge 0.15\%$ & RVOL $\ge 1.20$ | 418 | +4,512.47 | 117,526.44 | **-113,013.97** | **0.3874** | **-6.73** | **0.27** | **`FALSIFIED`** |
| **H24_V2_TOP5_BETA** | Daily Top-5 Trailing Beta vs NIFTY | 335 | +17,201.59 | 104,628.84 | **-87,427.26** | **0.4454** | **-5.85** | **1.15** | **`FALSIFIED`** |
| **H24_V3_TOP5_VOL** | Daily Top-5 Trailing Realized Volatility | 345 | +1,953.45 | 102,371.87 | **-100,418.42** | **0.4129** | **-6.87** | **0.13** | **`FALSIFIED`** |
| **H24_V4_ATR_ONLY** | ATR/Price $\ge 0.15\%$ only | 451 | +21,283.93 | 124,718.83 | **-103,434.90** | **0.4478** | **-5.81** | **1.19** | **`FALSIFIED`** |
| **H24_V5_BETA_GE_1** | Trailing 20-day Beta $\ge 1.0$ | 317 | +24,623.11 | 100,660.65 | **-76,037.54** | **0.4942** | **-5.29** | **1.71** | **`FALSIFIED`** |

---

## 3. Instrument-Level Decomposition & Quantitative Insights

Examining the performance of individual instruments in Resized Control vs Primary Candidate reveals why universe filtering failed to overcome transaction costs:

### Instrument Performance Breakdown (Resized Control on P1)

| Symbol | Trades | Gross P&L (₹) | Friction (₹) | Net P&L (₹) | Turnover (₹) | Net Exp (bps) | Breakeven (bps) | Win Rate |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **RELIANCE** | 15 | +6,275.63 | 4,098.18 | **+2,177.45** | 5,854,539 | **+3.72** | **10.72** | 60.0% |
| **SBIN** | 35 | +5,245.50 | 7,618.64 | **-2,373.14** | 10,883,765 | -2.18 | **4.82** | 42.9% |
| **HDFCBANK** | 72 | +7,866.13 | 15,020.63 | **-7,154.50** | 21,458,043 | -3.33 | 3.67 | 44.4% |
| **TCS** | 23 | -645.43 | 7,869.51 | **-8,514.94** | 11,242,163 | -7.57 | -0.57 | 34.8% |
| **LT** | 35 | +2,452.41 | 11,760.83 | **-9,308.42** | 16,801,179 | -5.54 | 1.46 | 40.0% |
| **INFY** | 38 | +332.83 | 9,712.53 | **-9,379.70** | 13,875,047 | -6.76 | 0.24 | 39.5% |
| **ITC** | 80 | -505.62 | 8,928.50 | **-9,434.12** | 12,754,994 | -7.40 | -0.40 | 38.8% |
| **ICICIBANK** | 45 | +3,672.14 | 14,025.25 | **-10,353.11** | 20,036,071 | -5.17 | 1.83 | 44.4% |
| **BHARTIARTL**| 49 | +3,379.95 | 14,886.00 | **-11,506.05** | 21,265,718 | -5.41 | 1.59 | 36.7% |
| **AXISBANK** | 89 | +242.80 | 32,850.86 | **-32,608.06** | 46,929,799 | -6.95 | 0.05 | 39.3% |
| **Total** | **481**| **+28,316.34**| **126,770.93**| **-98,454.59**| **180,950,217**| **-5.44** | **1.56** | **42.2%** |

### Key Takeaways

1. **Only RELIANCE Was Self-Sustaining**: RELIANCE was the sole symbol to produce a positive net P&L ($+₹2,177.45$) and a breakeven friction rate ($10.72$ bps) well above the statutory floor. However, with only 15 trades over 146 sessions, it cannot support an institutional mandate on its own.
2. **AXISBANK and ITC Dominated Frictional Decay**: AXISBANK alone generated 89 trades, $₹46.9\text{M}$ turnover, and a catastrophic $-₹32,608.06$ net loss (breakeven rate: $0.05$ bps). ITC generated 80 trades with negative gross alpha ($-₹505.62$) and $-₹9,434.12$ net loss.
3. **Why Volatility Gating Failed**: Simply filtering for high ATR/Price or high RVOL does not eliminate bad setups; high intraday volatility in Indian equities is frequently mean-reverting noise rather than directional expansion. When ATR expanded during opening whipsaws, the strategy entered late, getting caught in sharp counter-trend reversals.

---

## 4. Structured Artifact Inventory

The following authoritative JSON artifacts were materialized under `paper/sessions/H24_RESEARCH/`:

1. **Pre-Registration Contract**: [`h24_preregistered_experiment.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H24_RESEARCH/h24_preregistered_experiment.json)  
   Contains immutable pre-registered hypotheses, mathematical definitions, feature parameters, and falsification rules.
2. **Data Availability Audit**: [`h24_data_availability_audit.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H24_RESEARCH/h24_data_availability_audit.json)  
   Exhaustive certification that genuine bid-ask quotes are 100% unavailable in 5m OHLCV data, establishing the study strictly as a proxy-based evaluation.
3. **Performance Summary**: [`h24_performance_summary.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H24_RESEARCH/h24_performance_summary.json)  
   Complete metrics across all 7 configurations including trade counts, gross/net P&L, fees, slippage, net expectancy in bps, and breakeven rates.
4. **Instrument Metrics Summary**: [`h24_instrument_metrics.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H24_RESEARCH/h24_instrument_metrics.json)  
   Detailed symbol-by-symbol breakdown across all 10 equities for every configuration.
5. **Trade-Level Audit**: [`h24_trade_level_audit.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H24_RESEARCH/h24_trade_level_audit.json)  
   Contains 2,360 individual trade records with microsecond timestamps, entry/exit prices, and verified $\Delta = \text{₹}0.00$ parity.
6. **Governance Audit**: [`h24_governance_audit.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H24_RESEARCH/h24_governance_audit.json)  
   Independent risk certification of broker isolation, frozen production baseline, pristine P4 holdout protection, and candidate rejection verdict.

---

## 5. Formal Milestone Verdict & Next Steps

### Milestone Verdict: **`FALSIFIED_REJECTED`**
- Candidate configurations `H24_V1_VOL_RVOL_EXPANSION`, `H24_V2_TOP5_TRAILING_BETA`, `H24_V3_TOP5_TRAILING_VOLATILITY`, `H24_V4_ATR_EXPANSION_ONLY`, and `H24_V5_BETA_GE_1_0` are **rejected for production promotion** and will not advance to Partition 2 validation.
- Production baseline remains frozen at `RiskConfig(allow_resize=False)`.
- Partition 4 holdout remains sealed (`SEALED_PRISTINE`).

### Research Program Status: Closure of the 4 Pre-Registered Hypotheses
Milestone H24 concludes the four-hypothesis research backlog formulated in H20:
1. **`H-R1_MULTI_TIMEFRAME_TREND` (H21)**: **`FALSIFIED`** (Indicator phase lag collapsed gross alpha by 92.1%).
2. **`H-R2_DYNAMIC_VOLATILITY_TRAILING_STOP` (H22)**: **`FALSIFIED`** (Doubled trade duration and tripled gross alpha, but net P&L remained negative after 14.0 bps friction).
3. **`H-R3_REGIME_ADAPTIVE_ASYMMETRIC_EXPOSURE` (H23)**: **`FALSIFIED`** (Eliminated 95.5% of net strategy losses and achieved +6.04 IR, but net economics remained slightly negative at -₹4.4k).
4. **`H-R4_SPREAD_AWARE_HIGH_BETA_SELECTION` (H24)**: **`FALSIFIED`** (Breakeven friction rates remained below statutory floor of 2.47 bps RT; genuine spread data unavailable).

### Recommended Next Action
In strict accordance with Section 8 of the H24 directive (*"Do not automatically begin another strategy experiment if H24 fails; recommend a research-program decision review first"*), we recommend convening a **Comprehensive Research-Program Decision Review (H25)** to synthesize findings across H06–H24, review whether combining the validated elements (such as H23 regime gating + H22 holding extension) into a unified multi-factor architecture is economically viable, or whether the current 5-minute technical signal engine requires retirement.
