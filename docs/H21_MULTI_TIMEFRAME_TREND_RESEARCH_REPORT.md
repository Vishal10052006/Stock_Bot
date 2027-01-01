# STOCK_BOT H21 — Multi-Timeframe Trend Confirmation Research Report

**Roles:** Senior Quant Researcher, Quant Engineer, Independent Risk Reviewer  
**Date:** 2026-10-24  
**Status:** `FALSIFIED`  
**Repository:** `~/STOCK_MODEL/Stock_Bot`  
**Milestone:** H21  
**Hypothesis:** `H-R1_MULTI_TIMEFRAME_TREND`  
**Research Partition:** Partition 1 Discovery Only (`P1_IN_SAMPLE_DISCOVERY`)  
**Modes & Invariants:** `STOCK_BOT_LIVE_BROKER_ENABLED=false` | `OBSERVATION_ONLY` | Production Baseline Frozen (`RiskConfig(allow_resize=False)`) | Partition 4 Holdout `SEALED_PRISTINE`

---

## Executive Summary

Milestone H21 investigated hypothesis **`H-R1_MULTI_TIMEFRAME_TREND`**: whether confirming the existing 5-minute strategy entries with completed 15-minute and 60-minute higher-timeframe (HTF) trend information improves net expectancy after realistic transaction costs on **Partition 1 Discovery** (146 trading sessions, 109,100 strategy-ready rows).

The pre-registered hypothesis specified:
- **Target Net Expectancy**: $\ge +15.0$ bps of turnover after 14.0 bps round-trip friction.
- **Falsification Threshold**: Net Expectancy $\le +5.0$ bps of turnover, or turnover $> ₹100,000,000$ with negative net P&L.

### Empirical Verdict: **`FALSIFIED`**

All three pre-registered higher-timeframe trend confirmation variants met the strict falsification criteria:

1. **Primary Variant (`H21_V1_PRICE_EMA20`)**:
   - Filtered 1,109 out of 2,700 eligible signals ($41.1\%$ rejection rate), reducing executed trades from 481 to 383.
   - Gross alpha collapsed by **$92.1\%$** (from $+₹28,316.34$ down to $+₹2,242.80$).
   - Net P&L worsened from $-₹98,454.59$ to **$-₹113,381.40$** due to $₹115,624.20$ in transaction friction.
   - Net Expectancy fell to **$-6.86$ bps** of turnover ($₹165,177,430.14$ turnover).
   - Profit factor deteriorated from 0.462 to 0.350; win rate fell from 42.2% to 37.9%; max drawdown widened to 22.73%.

2. **Dual EMA Variant (`H21_V2_DUAL_EMA_9_21`)**:
   - Executed 345 trades on $₹155,946,053.78$ turnover.
   - Gross alpha dropped to $+₹10,434.16$; net loss was **$-₹98,728.08$**.
   - Net Expectancy was **$-6.33$ bps** of turnover (Verdict: `FALSIFIED`).

3. **Macro Structure Variant (`H21_V3_EMA_20_50_STRUCTURE`)**:
   - Executed 384 trades on $₹166,212,611.97$ turnover.
   - Gross alpha was $+₹11,464.94$; net loss was **$-₹104,883.89$**.
   - Net Expectancy was **$-6.31$ bps** of turnover (Verdict: `FALSIFIED`).

### Quantitative Diagnosis

Higher-timeframe trend confirmation fails due to **microstructure adverse selection caused by indicator phase lag**:
- In the Indian equity market, 5-minute setups capture early breakout and momentum inflections.
- Requiring both 15-minute and 60-minute indicators to confirm the trend introduces 15–60 minutes of phase lag. By the time the hourly trend turns bullish, intraday moves are overextended, resulting in buying local tops right before mean-reverting pullbacks.
- Crucially, short trades in P1 suffered severe alpha destruction: in Resized Control, short trades produced $+₹16,838.33$ gross alpha. Under HTF trend gating, short gross alpha inverted to **$-₹8,199.13$** because the filter forced short entries only after multi-day pullbacks were already exhausted.
- Turnover remained extreme ($₹155\text{M}$ to $₹166\text{M}$), ensuring that retail transaction friction ($₹109\text{k}$ to $₹116\text{k}$) dominated strategy economics.

---

## 1. Safety & Governance Preflight Verification

| Check | Required Boundary | Verified State | Audit Status |
| :--- | :--- | :--- | :--- |
| **Live Broker Lock** | `STOCK_BOT_LIVE_BROKER_ENABLED=false` | False | **PASS (ENFORCED)** |
| **Operational Mode** | `OBSERVATION_ONLY` | Observation Only | **PASS (ENFORCED)** |
| **Production Baseline** | `RiskConfig(allow_resize=False)` | Frozen Baseline | **PASS (ENFORCED)** |
| **Holdout Sealing** | Partition 4 unaccessed | Checked via `HoldoutGuard` | **PASS (SEALED)** |
| **Research Scope** | Partition 1 only | Dates $\le 2026-05-29$ (146 sessions) | **PASS (ISOLATED)** |
| **P2/P3 Sealing** | P2 unaccessed; P3 treated as observed | P1 only evaluated | **PASS (ENFORCED)** |
| **Artifact Preservation** | Prior milestone logs intact | Zero overwrite | **PASS (ENFORCED)** |

---

## 2. Pre-Registered Experiment Specification

Prior to execution, the immutable experiment specification was formalized in [`paper/sessions/H21_RESEARCH/h21_preregistered_experiment.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H21_RESEARCH/h21_preregistered_experiment.json):

```json
{
  "experiment_id": "H21_EXP_HR1_MULTI_TIMEFRAME_TREND",
  "hypothesis_id": "H-R1_MULTI_TIMEFRAME_TREND",
  "version": "1.0.0",
  "governance_mode": "RESEARCH_DISCOVERY_P1_ONLY",
  "source_dataset_sha256": "34b1a238663f20f58893ffbdd60c2efc63727bd98749c21cb5fe3596fbfba34d",
  "code_fingerprints": {
    "trading/strategy/engine.py": "1c3e3b36564af982bd6cd3cc8845cb3d4a22ceaef08829f27c7919998b2eefc3",
    "trading/strategy/baseline.py": "9d45c41790b2a12ae17f9b9ac2360f14f31ecd32db3307c9254abdc75bbaf522",
    "backtesting/engine.py": "eac164b6489a790859f8d16fc142e02692c1a42eee590a5bd1c77ab4debad718"
  }
}
```

### Pre-Declared Denominators & Metrics
- **Turnover Denominator**:
  $$\text{Turnover} = \sum_{i=1}^N (\text{Entry Price}_i + \text{Exit Price}_i) \times \text{Quantity}_i$$
- **Primary Metric (Net Expectancy)**:
  $$\text{Net Expectancy (bps)} = \frac{\sum_{i=1}^N \text{Net P\&L}_i}{\text{Turnover}} \times 10,000$$
- **Pre-Declared Thresholds**:
  - `PROMISING_IN_SAMPLE`: $\text{Net Expectancy} \ge +15.0$ bps, $\text{Net P\&L} > 0$, $\text{Trades} \ge 40$.
  - `FALSIFIED`: $\text{Net Expectancy} \le +5.0$ bps OR ($\text{Turnover} > ₹100,000,000$ and $\text{Net P\&L} < 0$).
  - `INCONCLUSIVE`: $+5.0 < \text{Net Expectancy} < +15.0$ bps OR $\text{Trades} < 40$.

---

## 3. Multi-Timeframe Feature Engineering & Causality Audit

### Aggregation Rules
1. **15-Minute Bars**:
   - Aggregated from consecutive 3-bar chunks of 5-minute candles per session (`group = bar_idx // 3`, 25 bars/session).
   - $\text{Open} = \text{Open}_0$, $\text{High} = \max(\text{High}_{0..2})$, $\text{Low} = \min(\text{Low}_{0..2})$, $\text{Close} = \text{Close}_2$, $\text{Volume} = \sum \text{Volume}_{0..2}$.
   - Completion timestamp: $T_{\text{complete}} = T_{\text{start}} + 15\text{m}$.
2. **60-Minute Bars**:
   - Aggregated from 12-bar chunks per session (`group = min(bar_idx // 12, 6)`, 7 bars/session).
   - Bars 0–5 cover 60 minutes each (09:15–10:15, 10:15–11:15, etc.). Bar 6 covers the final 15-minute residual (15:15–15:30).
   - Completion timestamp: $T_{\text{complete}} = T_{\text{start}} + 60\text{m}$ (or $+15\text{m}$ for residual).
3. **Causal Point-in-Time Availability**:
   - At 5-minute candle $t$ (which closes at $t_{\text{close}} = t + 5\text{m}$), only higher-timeframe bars with $T_{\text{complete}} \le t_{\text{close}}$ are available.
   - Merged using backward point-in-time `pd.merge_asof`.
   - Verified: at session open (09:15–09:20), only previous day completed bars are available (zero intra-day lookahead).
   - First completed 15m bar becomes available at 09:30:00 (for decision at 09:25 close).
   - First completed 60m bar becomes available at 10:15:00 (for decision at 10:10 close).

---

## 4. Comparative Evaluation Results on Partition 1

Evaluated across the 146 sessions of Partition 1 (109,100 strategy-ready rows, ₹500,000 starting equity, 14.0 bps RT friction):

| Metric | Frozen Baseline | Resized Control | Variant 1 (Price/EMA20) | Variant 2 (Dual EMA 9/21) | Variant 3 (Structure 20/50) |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **Allow Resize** | `False` | `True` | `True` | `True` | `True` |
| **HTF Filter** | None | None | Price vs EMA-20 | EMA 9 vs EMA 21 | EMA 20/50 + Price/EMA20 |
| **Eligible Setups** | 2,700 | 2,700 | 2,700 | 2,700 | 2,700 |
| **Filtered by Rule** | 0 | 0 | 1,109 (41.1%) | 1,475 (54.6%) | 1,278 (47.3%) |
| **Executed Trades** | **13** | **481** | **383** | **345** | **384** |
| Long Trades | 8 | 207 | 158 | 131 | 158 |
| Short Trades | 5 | 274 | 225 | 214 | 226 |
| **Gross P&L (₹)** | **+2,717.89** | **+28,316.34** | **+2,242.80** | **+10,434.16** | **+11,464.94** |
| Total Fees (₹) | 1,449.26 | 36,220.26 | 33,035.49 | 31,189.21 | 33,242.52 |
| Total Slippage (₹)| 3,623.16 | 90,550.67 | 82,588.72 | 77,973.03 | 83,106.31 |
| **Total Friction (₹)**| **5,072.43** | **126,770.93** | **115,624.20** | **109,162.24** | **116,348.83** |
| **Net P&L (₹)** | **-2,354.53** | **-98,454.59** | **-113,381.40** | **-98,728.08** | **-104,883.89** |
| **Turnover (₹)** | **7,246,321** | **181,101,319** | **165,177,430** | **155,946,054** | **166,212,612** |
| **Gross Expectancy**| +3.75 bps | +1.56 bps | +0.14 bps | +0.67 bps | +0.69 bps |
| **Net Expectancy** | **-3.25 bps** | **-5.44 bps** | **-6.86 bps** | **-6.33 bps** | **-6.31 bps** |
| **Win Rate** | 53.8% | 42.2% | 37.9% | 39.1% | 35.7% |
| **Profit Factor** | 0.810 | 0.462 | 0.350 | 0.400 | 0.389 |
| **Max Drawdown** | **1.55%** | **19.89%** | **22.73%** | **20.38%** | **21.03%** |
| **Predeclared Verdict**| `BASELINE` | `BENCHMARK` | **`FALSIFIED`** | **`FALSIFIED`** | **`FALSIFIED`** |

---

## 5. Directional Breakdown & Adverse Selection Mechanism

Decomposing trades into Long and Short demonstrates why the higher-timeframe filter degraded gross performance:

| Configuration | Direction | Trades | Gross P&L (₹) | Win Rate (%) | Net P&L (14 bps) (₹) |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **Resized Control** | LONG | 207 | +11,478.02 | 40.1% | -48,555.00 |
| **Resized Control** | SHORT | 274 | +16,838.33 | 43.8% | -49,899.59 |
| **H21_V1 (Price/EMA20)**| LONG | 158 | +10,441.93 | 38.0% | -41,978.05 |
| **H21_V1 (Price/EMA20)**| SHORT | 225 | **-8,199.13** | **37.8%** | **-71,403.35** |
| **H21_V2 (Dual EMA 9/21)**| LONG | 131 | +5,961.58 | 38.2% | -41,148.56 |
| **H21_V2 (Dual EMA 9/21)**| SHORT | 214 | +4,472.58 | 39.7% | -57,579.52 |
| **H21_V3 (Structure)** | LONG | 158 | +17,457.97 | 36.1% | -35,591.97 |
| **H21_V3 (Structure)** | SHORT | 226 | **-5,993.03** | **35.4%** | **-69,291.92** |

### Key Empirical Observations:
1. **Short Edge Inversion**: In the Resized Control, short trades were profitable before costs ($+₹16.8\text{k}$ gross). In Variant 1, short gross P&L inverted to **$-₹8.2\text{k}$** (and $-₹6.0\text{k}$ in Variant 3). Because P1 consists of bull and sideways regimes, an hourly downtrend confirmation only triggers near the end of pullbacks, shorting directly into support.
2. **Lagged Long Confirmation**: Long trades saw minimal gross improvement ($+₹10.4\text{k}$ to $+₹17.5\text{k}$), but win rates fell to $36-38\%$ because waiting for 15m/60m alignment caused entries at overextended price levels.
3. **Turnover Decay**: Slicing trade count by 20–28% failed to solve the turnover problem. Turnover remained above $₹155\text{M}$, while friction exceeded $₹109\text{k}$.

---

## 6. Trade-Level Reconciliation & Accounting Integrity

- **1,606 Total Trade Records Audited**:
  - `FROZEN_BASELINE`: 13 trades ($\sum \text{Gross} = ₹2,717.89, \sum \text{Net} = -₹2,354.53$)
  - `RESIZED_CONTROL`: 481 trades ($\sum \text{Gross} = ₹28,316.34, \sum \text{Net} = -₹98,454.59$)
  - `H21_V1_PRICE_EMA20`: 383 trades ($\sum \text{Gross} = ₹2,242.80, \sum \text{Net} = -₹113,381.40$)
  - `H21_V2_DUAL_EMA_9_21`: 345 trades ($\sum \text{Gross} = ₹10,434.16, \sum \text{Net} = -₹98,728.08$)
  - `H21_V3_EMA_20_50_STRUCTURE`: 384 trades ($\sum \text{Gross} = ₹11,464.94, \sum \text{Net} = -₹104,883.89$)
- **Parity**: Across all configurations, trade sums match performance summary metrics to $\Delta = \text{₹}0.00$.
- **Causality Integrity**: Zero lookahead detected. All higher-timeframe metrics were verified strictly point-in-time.

---

## 7. Deliverables Materialized

1. **Pre-Registered Experiment**: [`paper/sessions/H21_RESEARCH/h21_preregistered_experiment.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H21_RESEARCH/h21_preregistered_experiment.json)
2. **Performance Summary**: [`paper/sessions/H21_RESEARCH/h21_performance_summary.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H21_RESEARCH/h21_performance_summary.json)
3. **Trade-Level Audit**: [`paper/sessions/H21_RESEARCH/h21_trade_level_audit.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H21_RESEARCH/h21_trade_level_audit.json)
4. **Causality & Boundary Audit**: [`paper/sessions/H21_RESEARCH/h21_causality_audit.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H21_RESEARCH/h21_causality_audit.json)
5. **Governance Audit**: [`paper/sessions/H21_RESEARCH/h21_governance_audit.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H21_RESEARCH/h21_governance_audit.json)
6. **Execution Runner**: [`scripts/run_h21_multi_timeframe_trend_research.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/scripts/run_h21_multi_timeframe_trend_research.py)
7. **Authoritative Report**: [`docs/H21_MULTI_TIMEFRAME_TREND_RESEARCH_REPORT.md`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/H21_MULTI_TIMEFRAME_TREND_RESEARCH_REPORT.md)

---

## 8. Final Governance Decision

**Formal Milestone Verdict:** **`FALSIFIED`**

- **Conclusion**: Higher-timeframe trend confirmation (15m and 60m EMA alignment) fails to improve net expectancy after transaction costs on Partition 1 Discovery. It exacerbates losses by introducing phase lag, buying late in intraday moves, and severely degrading short alpha.
- **Candidate Status**: `H-R1_MULTI_TIMEFRAME_TREND` is formally closed as **`REJECTED_FALSIFIED`**. It will not be evaluated on P2, P3, or P4.
- **Production Baseline**: Preserved frozen at `RiskConfig(allow_resize=False)`.
- **Holdout Stewardship**: Partition 4 remains sealed and untouched (`SEALED_PRISTINE`).
- **Next Permitted Milestone**: **`H22 — Volatility-Normalized Dynamic Trailing Stop Research (Hypothesis H-R2 on P1)`**.

