# STOCK_BOT H23 — Point-in-Time Regime-Adaptive Directional Gating Research Report

**Roles:** Senior Quant Researcher, Quant Engineer, Independent Risk Reviewer  
**Date:** 2026-10-24  
**Status:** `FALSIFIED`  
**Repository:** `~/STOCK_MODEL/Stock_Bot`  
**Milestone:** H23  
**Hypothesis:** `H-R3_REGIME_ADAPTIVE_ASYMMETRIC_EXPOSURE`  
**Research Partition:** Partition 1 Discovery Only (`P1_IN_SAMPLE_DISCOVERY`, 146 sessions: `2025-10-24` to `2026-05-29`)  
**Modes & Invariants:** `STOCK_BOT_LIVE_BROKER_ENABLED=false` | `OBSERVATION_ONLY` | Production Baseline Frozen (`RiskConfig(allow_resize=False)`) | Partition 4 Holdout `SEALED_PRISTINE`

---

## Executive Summary

Milestone H23 evaluated hypothesis **`H-R3_REGIME_ADAPTIVE_ASYMMETRIC_EXPOSURE`**: whether a point-in-time, causal market-regime classifier that selectively gates long and short strategy entries can improve net trade expectancy after 14.0 bps round-trip transaction friction on **Partition 1 Discovery** (146 trading sessions, 10 instruments, 109,100 strategy-ready rows).

The pre-registered hypothesis specified:
- **Primary Metric**: Annualized Information Ratio $\ge 1.00$ relative to Resized Control, with positive total net economics ($\text{Net P\&L} > 0$), minimum trade count $\ge 40$, and Bull-regime net performance improving over control.
- **Falsification Threshold**: Annualized Information Ratio $< 0.50$, OR Bull-regime net performance deteriorates, OR total Net P&L remains negative after 14.0 bps friction.

### Empirical Verdict: **`FALSIFIED`**

While regime-adaptive directional gating demonstrated extraordinary structural loss-mitigation power—eliminating **$95.5\%$ of net strategy losses** ($-₹4,442.83$ vs $-₹98,454.59$) and delivering an **Annualized Information Ratio of +6.0391** relative to Resized Control—**total net economics remained negative**:

1. **Primary Candidate (`H23_V1_STRICT_TREND_GATING`)**:
   - **Gating Rules**: Longs only in Bull, Shorts only in Bear, strictly fail-closed (No Trade) in Sideways, Transitional, and Warmup.
   - **Trade Count**: Reduced from 481 to 86 trades ($-82.1\%$ trade reduction), eliminating 395 unprofitable/churn trades.
   - **Gross Alpha**: Maintained $+₹17,600.80$ across just 86 trades ($₹204.66$/trade gross edge).
   - **Friction Reduction**: Transaction friction fell by **$82.6\%$** (from $₹126,770.93$ to $₹22,043.64$), saving $₹104,727.29$ in broker fees and execution slippage.
   - **Net P&L Improvement**: Improved net P&L by **$+₹94,011.76$** relative to control ($-₹4,442.83$ vs $-₹98,454.59$).
   - **Information Ratio**: Achieved an annualized **Information Ratio of +6.0391** vs Resized Control.
   - **Bull Regime Success**: Turned Bull-regime net performance from negative to positive (**$+₹3,470.70$** vs $-₹5,613.70$ in control).
   - **Falsification Trigger**: Total Net P&L remained **$-₹4,442.83$** (Net Profit Factor: **0.8323**), failing the non-negotiable positive net economics requirement.
   - **Verdict**: **`FALSIFIED`** (candidate rejected for production promotion).

2. **Trend + Transitional Variant (`H23_V2_TREND_PLUS_TRANSITIONAL`)**:
   - Executed 155 trades; gross alpha rose to $+₹27,793.71$.
   - Friction of $₹38,983.51$ produced a net loss of **$-₹11,189.80$** (Net PF: 0.7679, IR vs Control: +6.0607). Verdict: `FALSIFIED`.

3. **Permissive Sideways Ablation (`H23_V3_PERMISSIVE_SIDEWAYS`)**:
   - Permitting trading during Sideways regimes expanded trade count to 280 trades and friction to $₹77,874.54$.
   - Net loss ballooned to **$-₹61,183.99$** (Net PF: 0.4379, IR vs Control: +2.9555). This proves conclusively that Sideways regimes are the primary driver of catastrophic transaction friction churn.

4. **Warmup Exclusion Only Ablation (`H23_V4_WARMUP_FILTER_ONLY`)**:
   - Disabling directional gating while only excluding Warmup sessions resulted in 434 trades, $₹114,770.47$ in friction, and a net loss of **$-₹87,074.81$** (Net PF: 0.4825).

---

## 1. Governance & Safety Compliance

Throughout Milestone H23, all safety and research invariants were strictly maintained:
- `STOCK_BOT_LIVE_BROKER_ENABLED=false` was verified; observation-only authority was maintained.
- Production baseline `RiskConfig(allow_resize=False)` remained frozen.
- `HoldoutGuard` verified access boundaries: Partition 1 discovery (`2025-10-24` to `2026-05-29`) was authorized; Partition 4 pristine holdout (`2026-09-16` to `2026-10-24`) remained sealed (`SEALED_PRISTINE`).
- Point-in-time causality: NIFTY 50 macro regimes were calculated causally from 20-day completed daily bars lagged by 1 session (`shift(1)`). Zero same-day or future lookahead.
- Fail-closed execution: Sessions prior to 20-day benchmark history were marked `WARMUP` and gated to `NO_TRADE`.

---

## 2. Replay Matrix & Performance Metrics

Evaluated on Partition 1 Discovery (146 sessions, 10 equities, 109,100 rows) under identical retail discount broker assumptions (5.0 bps slippage per side, 2.0 bps fee per side = 14.0 bps round-trip friction):

| Configuration | Gating Logic | Trades | Gross P&L (₹) | Friction (₹) | Net P&L (₹) | Net PF | Sharpe | IR (vs Control) | Verdict |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **FROZEN_BASELINE** | No gating (`allow_resize=False`) | 13 | +2,717.89 | 5,072.43 | -2,354.53 | 0.8100 | -0.3644 | +6.9169 | `CONTROL` |
| **RESIZED_CONTROL** | No gating (`allow_resize=True`) | 481 | +28,316.34 | 126,770.93 | -98,454.59 | 0.4616 | -6.8320 | 0.0000 | `CONTROL` |
| **H23_V1_STRICT_TREND** | Long in Bull, Short in Bear, 0 in Sideways/Trans/Warmup | 86 | +17,600.80 | 22,043.64 | **-4,442.83** | **0.8323** | **-0.6835** | **+6.0391** | **`FALSIFIED`** |
| **H23_V2_TREND_PLUS_TRANS** | Long in Bull, Short in Bear/Trans, 0 in Sideways/Warmup | 155 | +27,793.71 | 38,983.51 | -11,189.80 | 0.7679 | -1.3392 | +6.0607 | **`FALSIFIED`** |
| **H23_V3_PERMISSIVE_SIDEWAYS** | Long in Bull, Short in Bear, Both in Sideways | 280 | +16,690.55 | 77,874.54 | -61,183.99 | 0.4379 | -4.8451 | +2.9555 | **`FALSIFIED`** |
| **H23_V4_WARMUP_FILTER_ONLY** | No trade in Warmup, trade all other regimes | 434 | +27,695.67 | 114,770.47 | -87,074.81 | 0.4825 | -6.3421 | +2.0595 | **`FALSIFIED`** |

---

## 3. Regime Decomposition & Quantitative Attribution

Examining the performance of Resized Control vs Primary Candidate (`H23_V1_STRICT_TREND_GATING`) across the 146 sessions of Partition 1 reveals the precise mechanics of regime gating:

### Performance by Macro Regime: Resized Control vs H23_V1

| Regime | Sessions | Control Trades | Control Net P&L (₹) | H23_V1 Trades | H23_V1 Gross (₹) | H23_V1 Friction (₹) | H23_V1 Net P&L (₹) | Net P&L Delta (₹) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **WARMUP** | 21 | 56 | -19,996.08 | 0 | 0.00 | 0.00 | 0.00 | **+19,996.08** |
| **BULL** | 9 | 32 | -5,613.70 | 16 | +8,888.69 | 5,417.98 | **+3,470.70** | **+9,084.40** |
| **BEAR** | 20 | 108 | -12,053.65 | 70 | +8,712.12 | 16,625.66 | **-7,913.54** | **+4,140.11** |
| **SIDEWAYS** | 73 | 187 | -50,516.90 | 0 | 0.00 | 0.00 | 0.00 | **+50,516.90** |
| **TRANSITIONAL** | 23 | 98 | -10,274.26 | 0 | 0.00 | 0.00 | 0.00 | **+10,274.26** |
| **Total** | **146** | **481** | **-98,454.59** | **86** | **+17,600.80** | **22,043.64** | **-4,442.83** | **+94,011.76** |

### Critical Analytical Takeaways

1. **Bull Regime Net Profitability**: In Bull markets, Resized Control traded both long and short, suffering $-₹7,078.28$ in losses on counter-trend shorts. By restricting entries to Longs only, `H23_V1` generated **$+₹3,470.70$ net profit after full 14.0 bps friction** (62.5% win rate, 1.64 Profit Factor).
2. **Sideways Elimination is Non-Negotiable**: Sideways markets represent $50.0\%$ of all trading sessions (73/146) but accounted for **$51.3\%$ of total control losses** ($-₹50,516.90$). Gating Sideways completely eliminated $₹53.6\text{k}$ in friction churn without sacrificing gross alpha.
3. **The Bear Regime Asymmetry**: In Bear regimes, Short entries produced $+₹8,712.12$ in gross alpha across 70 trades. However, $₹16,625.66$ in retail friction outpaced gross returns, generating a net loss of $-₹7,913.54$. This single regime accounted for all of H23_V1's remaining losses.
4. **Why the Hypothesis Failed**: While H-R3 achieved its information-ratio target (+6.0391 vs $\ge 1.00$) and improved Bull performance (+₹3,470.70 vs -₹5,613.70), it failed the non-negotiable rule: **total Net P&L must be positive**. Equal-weight stock selection still included low-volatility names (e.g. ITC, INFY) whose moves were insufficient to cover 14.0 bps friction during bear pullbacks.

---

## 4. Structured Artifact Inventory

The following authoritative JSON artifacts were materialized under `paper/sessions/H23_RESEARCH/`:

1. **Pre-Registration Contract**: [`h23_preregistered_experiment.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H23_RESEARCH/h23_preregistered_experiment.json)  
   Contains immutable pre-registered hypotheses, mathematical definitions, feature parameters, and falsification rules.
2. **Performance Summary**: [`h23_performance_summary.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H23_RESEARCH/h23_performance_summary.json)  
   Quantitative breakdown across all 6 configurations including trade counts, gross/net P&L, fees, slippage, Sharpe ratios, and Information Ratios.
3. **Regime Metrics Summary**: [`h23_regime_metrics.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H23_RESEARCH/h23_regime_metrics.json)  
   Detailed breakdown of trade counts, gross P&L, friction, and net P&L across all 5 macro regimes (Warmup, Bull, Bear, Sideways, Transitional).
4. **Trade-Level Audit**: [`h23_trade_level_audit.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H23_RESEARCH/h23_trade_level_audit.json)  
   Contains 1,449 individual trade execution records with microsecond timestamps, entry/exit prices, holding durations, and exact fee/slippage parity verification ($\Delta = \text{₹}0.00$).
5. **Causality & Invariant Audit**: [`h23_causality_audit.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H23_RESEARCH/h23_causality_audit.json)  
   Authoritative certification of point-in-time daily NIFTY lagging (`shift(1)`), fail-closed warmup handling, and 15:25 IST session-end square-off.
6. **Governance Audit**: [`h23_governance_audit.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H23_RESEARCH/h23_governance_audit.json)  
   Independent risk certification of broker isolation, frozen production baseline, pristine P4 holdout protection, and candidate rejection verdict.

---

## 5. Formal Milestone Verdict & Next Steps

### Milestone Verdict: **`FALSIFIED_REJECTED`**
- Candidate configurations `H23_V1_STRICT_TREND_GATING`, `H23_V2_TREND_PLUS_TRANSITIONAL`, `H23_V3_PERMISSIVE_SIDEWAYS`, and `H23_V4_WARMUP_FILTER_ONLY` are **rejected for production promotion** and will not advance to Partition 2 validation.
- Production baseline remains frozen at `RiskConfig(allow_resize=False)`.
- Partition 4 holdout remains sealed (`SEALED_PRISTINE`).

### Research Transition to H24
Having closed H21 (HTF Trend: Falsified), H22 (Trailing Stop: Falsified on net economics), and H23 (Regime Gating: Falsified on net economics despite +6.04 IR), the final hypothesis in the pre-registered research backlog is:
- **Milestone**: **`H24 — Spread-Aware High-Beta Instrument Selection Research`**
- **Hypothesis**: **`H-R4_SPREAD_AWARE_HIGH_BETA_SELECTION`**
- **Core Concept**: Equal-weight trading across all 10 universe symbols forces trades into low-beta, tight-range stocks (e.g., ITC, INFY, TCS) whose 5-minute volatility cannot overcome 14.0 bps friction. Dynamically selecting only high-beta / high-ATR expansion instruments ($\text{ATR}_{14} / \text{Price} \ge 0.15\%$) concentrates risk capital into names with sufficient amplitude to generate breakeven friction rates above the statutory $2.47$ bps floor.
- **Partition**: Partition 1 Discovery only (`P1_IN_SAMPLE_DISCOVERY`).

