# STOCK_BOT H22 — Volatility-Normalized Dynamic Trailing Stop Research Report

**Roles:** Senior Quant Researcher, Quant Engineer, Independent Risk Reviewer  
**Date:** 2026-10-24  
**Status:** `FALSIFIED`  
**Repository:** `~/STOCK_MODEL/Stock_Bot`  
**Milestone:** H22  
**Hypothesis:** `H-R2_DYNAMIC_VOLATILITY_TRAILING_STOP`  
**Research Partition:** Partition 1 Discovery Only (`P1_IN_SAMPLE_DISCOVERY`)  
**Modes & Invariants:** `STOCK_BOT_LIVE_BROKER_ENABLED=false` | `OBSERVATION_ONLY` | Production Baseline Frozen (`RiskConfig(allow_resize=False)`) | Partition 4 Holdout `SEALED_PRISTINE`

---

## Executive Summary

Milestone H22 investigated hypothesis **`H-R2_DYNAMIC_VOLATILITY_TRAILING_STOP`**: whether replacing fixed 1.5R profit targets with an ATR-normalized dynamic trailing stop and extending the holding horizon from 60 minutes to full intraday improves net trade expectancy and payoff characteristics after realistic transaction costs (14.0 bps round-trip friction) on **Partition 1 Discovery** (146 trading sessions, 109,100 strategy-ready rows, `2025-10-24` to `2026-05-29`).

The pre-registered hypothesis specified:
- **Target Net Profit Factor**: $\ge 1.35$ after 14.0 bps RT friction, with Net P&L $> 0$, Trade count $\ge 40$, and Average Holding Duration increasing by $\ge 50\%$ over control ($> 66.41$ minutes).
- **Falsification Threshold**: Net Profit Factor $< 1.15$, OR Average Holding Duration fails to increase by $\ge 50\%$ relative to control ($\le 66.41$ minutes), OR Net P&L remains negative.

### Empirical Verdict: **`FALSIFIED`**

While the volatility-normalized dynamic trailing stop successfully achieved its structural objectives of doubling trade holding duration (from 44.3 minutes to 91.4–101.7 minutes) and significantly expanding gross alpha (from $+₹28,316.34$ in control to $+₹65,943.80$ in V1 and $+₹92,661.32$ in V2), **all variants remained unprofitable net of transaction friction**:

1. **Primary Candidate (`H22_V1_TRAIL_2_5_ATR`)**:
   - **Trade Count**: Reduced from 481 to 369 ($-23.3\%$ turnover reduction).
   - **Average Holding Duration**: Increased from **44.3 minutes to 91.4 minutes** ($+106.3\%$ increase, exceeding the $+50\%$ target). Median duration rose to 70.0 minutes; 90th percentile reached 180.0 minutes.
   - **Gross Alpha**: Rose from $+₹28,316.34$ to **$+₹65,943.80$** ($+132.9\%$ expansion). Gross Profit Factor rose from 1.2609 to 1.5969.
   - **Friction**: Reduced from $₹126,770.93$ to **$₹107,069.16$** ($-15.5\%$ friction savings).
   - **Net Performance**: Net P&L improved by $+₹57,329.23$ relative to control, but remained **$-₹41,125.36$**.
   - **Net Profit Factor**: **0.7718**, which is strictly below the $1.15$ falsification threshold.
   - **Verdict**: **`FALSIFIED`** (rejected for production advancement).

2. **Tighter Trailing Stop (`H22_V2_TRAIL_2_0_ATR`)**:
   - Executed 382 trades; average duration 82.1 minutes.
   - Gross alpha expanded to **$+₹92,661.32$** (Gross PF: 1.8944).
   - Friction of $₹114,539.31$ resulted in **$-₹21,877.99$** net P&L.
   - Net Profit Factor: **0.8736** (Verdict: `FALSIFIED`).

3. **Looser Trailing Stop (`H22_V3_TRAIL_3_0_ATR`)**:
   - Executed 345 trades; average duration 101.7 minutes ($+129.6\%$ increase).
   - Gross alpha reached **$+₹87,193.38$** (Gross PF: 1.8000).
   - Friction of $₹102,182.36$ resulted in **$-₹14,988.98$** net P&L.
   - Net Profit Factor: **0.9145** (Verdict: `FALSIFIED`).

4. **Holding Horizon Ablation (`H22_V4_TRAIL_2_5_ATR_FIXED_60M`)**:
   - Applying the 2.5x ATR trailing stop while retaining the legacy 60-minute holding cutoff produced an average duration of 46.8 minutes.
   - Gross alpha collapsed back to **$+₹33,262.85$**, and net P&L collapsed to **$-₹94,433.67$** (Net PF: 0.4902).
   - This proves that holding horizon extension is the necessary catalyst for momentum runner capture, but trailing stops alone cannot overcome unconditioned entry noise.

---

## 1. Governance & Safety Compliance

Prior to and throughout the execution of H22, all safety invariants were strictly enforced:
- `STOCK_BOT_LIVE_BROKER_ENABLED=false` was verified; observation-only authority was maintained.
- Production baseline `RiskConfig(allow_resize=False)` remained frozen.
- `HoldoutGuard` verified access boundaries: Partition 1 discovery (`2025-10-24` to `2026-05-29`) was granted; Partition 4 holdout (`2026-09-16` to `2026-10-24`) was verified to be strictly protected and sealed (`SEALED_PRISTINE`).
- Zero lookahead: point-in-time `atr_14` calculated causally from completed 5-minute candles; trailing stops ratcheted strictly monotonically based only on prior bars.
- Dual-trigger precedence: in accordance with conservative backtesting principles, stop evaluation took strict precedence over targets on every bar.
- Daily square-off: all open trades were closed at 15:25 IST on the session-end candle; zero overnight risk was carried.

---

## 2. Replay Matrix & Performance Metrics

All configurations were evaluated on Partition 1 Discovery (146 sessions, 10 instruments, 109,100 rows) under identical retail discount broker assumptions:
- Starting equity: $₹500,000.00$.
- Execution friction: 5.0 bps slippage per side + 2.0 bps brokerage per side ($14.0$ bps round-trip).

| Configuration | Allow Resize | Trailing Mult | Max Hold | Trades | Gross P&L (₹) | Friction (₹) | Net P&L (₹) | Gross PF | Net PF | Avg Dur (m) | Median Dur (m) | Net Exp (bps) | Verdict |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **FROZEN_BASELINE** | No | None (1.5R) | 60m | 13 | +2,717.89 | 5,072.43 | -2,354.53 | 1.2824 | 0.8100 | 43.8 | 60.0 | -6.50 | `CONTROL` |
| **RESIZED_CONTROL** | Yes | None (1.5R) | 60m | 481 | +28,316.34 | 126,770.93 | -98,454.59 | 1.2609 | 0.4616 | 44.3 | 60.0 | -5.44 | `CONTROL` |
| **H22_V1_TRAIL_2_5_ATR** | Yes | 2.5x ATR | 375m | 369 | +65,943.80 | 107,069.16 | -41,125.36 | 1.5969 | **0.7718** | **91.4** | 70.0 | -2.69 | `FALSIFIED` |
| **H22_V2_TRAIL_2_0_ATR** | Yes | 2.0x ATR | 375m | 382 | +92,661.32 | 114,539.31 | -21,877.99 | 1.8944 | **0.8736** | 82.1 | 60.0 | -1.34 | `FALSIFIED` |
| **H22_V3_TRAIL_3_0_ATR** | Yes | 3.0x ATR | 375m | 345 | +87,193.38 | 102,182.36 | -14,988.98 | 1.8000 | **0.9145** | 101.7 | 70.0 | -1.03 | `FALSIFIED` |
| **H22_V4_TRAIL_2_5_ATR_60M** | Yes | 2.5x ATR | 60m | 412 | +33,262.85 | 127,696.53 | -94,433.67 | 1.3033 | **0.4902** | 46.8 | 60.0 | -5.18 | `FALSIFIED` |

---

## 3. Quantitative Analysis & Mechanism Insights

### A. The Mechanism Succeeded: Trailing Stops Rescued Gross Alpha
In the baseline strategy, trades were prematurely curtailed either by a rigid 1.5R profit target or by a 60-minute holding expiration. This artificially truncated winning momentum runs.
By replacing the fixed target with a dynamic ATR trailing stop and permitting intraday holding up to session close:
- Average trade duration increased from **44.3 minutes to 91.4 minutes** in the primary candidate ($+106.3\%$).
- Gross profit factor expanded from **1.261 to 1.597** in V1, **1.894** in V2, and **1.800** in V3.
- Gross P&L expanded from $+₹28.3\text{k}$ to $+₹65.9\text{k}$ ($+132.9\%$) in V1, $+₹92.7\text{k}$ ($+227.2\%$) in V2, and $+₹87.2\text{k}$ ($+207.9\%$) in V3.
- Trade count declined from 481 to 369–345, reducing transaction churn.

### B. The Friction Hurdle: Why the Hypothesis Was Falsified
Despite gross alpha tripling, total friction remained overwhelming ($₹102\text{k}$ to $₹114\text{k}$).
- Even in the best-performing sensitivity variant (`H22_V3_TRAIL_3_0_ATR`), friction of $₹102,182.36$ exceeded gross alpha ($+₹87,193.38$), leaving a net loss of $-₹14,988.98$ (Net Expectancy: $-1.03$ bps).
- The statutory breakeven friction rate for V3 is **$11.94$ bps RT**, which is still below the realistic $14.0$ bps retail friction floor.
- Because Net P&L remained negative and Net Profit Factor was below $1.15$ in all variants, hypothesis **`H-R2` is definitively falsified**.

### C. The Ablation Proof: Horizon Extension vs Trailing Ratchet
Ablation candidate `H22_V4_TRAIL_2_5_ATR_FIXED_60M` isolated the contribution of the trailing ratchet from the extended holding horizon:
- With the 60-minute cutoff enforced, average duration remained at 46.8 minutes.
- Gross alpha collapsed by $49.6\%$ (from $+₹65.9\text{k}$ down to $+₹33.3\text{k}$).
- Net P&L plunged to $-₹94,433.67$ (Net PF: 0.4902).
- **Conclusion**: A trailing stop without an extended holding horizon is ineffective because momentum trends require $> 60$ minutes to develop. However, extending the holding horizon without directional regime gating allows adverse counter-trend trades to drift into large intraday losses before triggering trailing stops.

---

## 4. Structured Artifact Inventory

The following authoritative JSON artifacts were materialized under `paper/sessions/H22_RESEARCH/`:

1. **Pre-Registration Contract**: [`h22_preregistered_experiment.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H22_RESEARCH/h22_preregistered_experiment.json)  
   Contains immutable pre-registered hypotheses, baselines, metric definitions, and falsification rules.
2. **Performance Summary**: [`h22_performance_summary.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H22_RESEARCH/h22_performance_summary.json)  
   Full quantitative breakdown of all 6 configurations across trade counts, P&L, fees, slippage, gross/net profit factors, duration distributions, turnover, and verdicts.
3. **Trade-Level Audit**: [`h22_trade_level_audit.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H22_RESEARCH/h22_trade_level_audit.json)  
   Contains 2,002 individual trade execution records with microsecond timestamps, entry/exit prices, holding durations, and exact fee/slippage parity verification ($\Delta = \text{₹}0.00$).
4. **Causality & Invariant Audit**: [`h22_causality_audit.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H22_RESEARCH/h22_causality_audit.json)  
   Authoritative certification of point-in-time ATR causality, monotonic stop ratcheting, conservative dual-trigger priority, and 15:25 IST session-end square-off.
5. **Governance Audit**: [`h22_governance_audit.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H22_RESEARCH/h22_governance_audit.json)  
   Independent risk certification of broker isolation, frozen production baseline, pristine P4 holdout protection, and candidate rejection verdict.

---

## 5. Formal Milestone Verdict & Next Steps

### Milestone Verdict: **`FALSIFIED_REJECTED`**
- Candidate configurations `H22_V1_TRAIL_2_5_ATR`, `H22_V2_TRAIL_2_0_ATR`, `H22_V3_TRAIL_3_0_ATR`, and `H22_V4_TRAIL_2_5_ATR_FIXED_60M` are **rejected for production promotion** and will not advance to Partition 2 validation.
- Production baseline remains frozen at `RiskConfig(allow_resize=False)`.
- Partition 4 holdout remains sealed (`SEALED_PRISTINE`).

### Research Transition to H23
Having closed H21 (HTF Trend Confirmation: Falsified) and H22 (Dynamic Trailing Stop: Falsified on net economics, though successful in gross alpha expansion), the next hypothesis in the pre-registered research backlog is:
- **Milestone**: **`H23 — Point-in-Time Regime-Adaptive Directional Gating Research`**
- **Hypothesis**: **`H-R3_REGIME_ADAPTIVE_ASYMMETRIC_EXPOSURE`**
- **Core Concept**: Use point-in-time macro regime signals (e.g. NIFTY 50 20-day benchmark return / 50-day EMA slope) to dynamically restrict trade direction (Longs-only in Bull, Shorts-only in Bear, reduced size in Sideways). This directly targets the root cause identified in H18 and H22: unconditioned entries in hostile macro regimes that generate excessive counter-trend losers.
- **Partition**: Partition 1 Discovery only (`P1_IN_SAMPLE_DISCOVERY`).

