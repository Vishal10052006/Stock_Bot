# STOCK_BOT H20 — Evidence Closure & Research Reset Report

**Roles:** Quant Research Lead, Independent Risk Officer, Data Integrity Auditor  
**Date:** 2026-10-24  
**Status:** `EVIDENCE_CLOSED_RESEARCH_PLAN_READY`  
**Repository:** `~/STOCK_MODEL/Stock_Bot`  
**Modes & Invariants:** `STOCK_BOT_LIVE_BROKER_ENABLED=false` | `OBSERVATION_ONLY` | Production Baseline Frozen (`RiskConfig(allow_resize=False)`) | Partition 4 Holdout `SEALED_PRISTINE`

---

## Executive Summary

Milestone H20 closes all outstanding empirical, methodological, and documentation discrepancies identified across H18 and H19. It formalizes a rigorous research reset for subsequent alpha discovery without introducing, fitting, or deploying any new trading strategy.

### Core Governance & Empirical Findings

1. **Row Count & Warm-Up Reconciliation**:
   - Total expected raw candles across Partitions 1, 2, and 3: **165,750 bars** (10 instruments $\times$ 75 bars/session $\times$ 221 sessions).
   - Actual strategy-ready rows across P1, P2, and P3: **165,350 rows**.
   - Net discrepancy: Exactly **400 rows** ($0.241\%$ of the non-holdout corpus), concentrated entirely on Session 1 (`2025-10-24`) between 09:15:00 and 12:30:00 IST ($40 \text{ bars} \times 10 \text{ instruments} = 400$).
   - **Root Cause & Drafting Clarification**: H16's partition manifest (`h16_chronological_partitions.json`) stated that indicators require 40 bars initialization "per session". This was a documentation drafting inaccuracy. The production `IndicatorEngine` maintains continuous rolling series state across sessions; hence, the 40-bar warm-up exclusion occurs exclusively at the dataset onset. Zero data is missing, and all four configurations received identical row-level inputs.

2. **Trade-Level Accounting Parity**:
   - Audited **1,570 executed trade records** across all 12 partition-configuration combinations.
   - Parity between trade sums ($\sum \text{Gross}$, $\sum \text{Fees}$, $\sum \text{Slippage}$, $\sum \text{Friction}$, $\sum \text{Net}$) and reported partition-level metrics matches to **$\Delta = \text{₹}0.00$** exact precision.

3. **Transaction Cost Sensitivity & Breakeven Threshold**:
   - Resized Control generated $+₹10,459.30$ gross alpha across P1+P2 on $₹229,630,083.06$ turnover ($580$ trades).
   - Breakeven round-trip friction is **$0.911$ bps RT** ($0.00911\%$).
   - Non-negotiable statutory NSE cash intraday costs (STT, exchange fees, SEBI turnover, stamp duty, GST) total **$2.47$ bps RT** ($2.7\times$ the breakeven rate). The strategy cannot be traded profitably under any execution architecture.
   - **Discrepancy in `MAKER_LOW` Tier Labeling**: In `scripts/run_h18_cross_regime_validation.py`, the `MAKER_LOW` tuple was labeled `"Maker Low (4.0 bps RT / 2.0 bps per side)"`, but passed parameters `slip=2.0` and `fee=1.0` (3.0 bps per side $\times$ 2 = 6.0 bps RT). Recomputing at genuine 4.0 bps RT confirms Net P&L remains negative at $-₹35,466.72$, affirming candidate rejection.

4. **Production Baseline & Candidate Decisions**:
   - `RULE_2_DAY_RETURN`: **`REJECTED_FOR_PRODUCTION`** (loses $-₹164,343.67$ net in P1+P2).
   - `RULE_4_MACRO_SHORTS_ONLY`: **`REJECTED_FOR_PRODUCTION`** (loses $-₹86,142.85$ net in P1+P2).
   - `RESIZED_CONTROL`: **`REJECTED_FOR_PRODUCTION`** (breakeven $0.91$ bps vs statutory floor $2.47$ bps).
   - `FROZEN_BASELINE`: **`PRESERVE_FROZEN`** (drawdown contained to $1.55\%$).
   - **Baseline Profitability Caveat**: The frozen baseline is **NOT** profitable (net P&L was $-₹4,474.20$ in P1+P2 and $-₹7,463.42$ in P1..P3). Preservation is justified strictly by capital preservation and risk containment during micro-timeframe noise regimes, not positive expectancy.

5. **Holdout Stewardship**:
   - Partition 4 (`2026-09-16` to `2026-10-24`, 26 sessions) is verified **`SEALED_PRISTINE`**. Max timestamp in strategy parquet is `2026-09-15 09:55:00 UTC`. Zero P4 trades or performance statistics have been generated or inspected.

---

## Section A: Mandatory Safety & Governance Verification

All non-negotiable safety boundaries remain strictly enforced throughout H20:

| Governance Check | Required Boundary | Verified Operational State | Audit Status |
| :--- | :--- | :--- | :--- |
| **Live Broker Lock** | `STOCK_BOT_LIVE_BROKER_ENABLED=false` | False | **PASS (ENFORCED)** |
| **Operational Mode** | `OBSERVATION_ONLY` | Observation Only | **PASS (ENFORCED)** |
| **Production Baseline** | `RiskConfig(allow_resize=False)` | Frozen Baseline | **PASS (ENFORCED)** |
| **Broker Interactions** | Zero live/paper broker calls | 0 Orders Submitted/Modified | **PASS (ENFORCED)** |
| **Holdout Sealing** | P4 data and strategy outcomes uninspected | Zero P4 trades or metrics | **PASS (SEALED)** |
| **P3 Designation** | `PREVIOUSLY_OBSERVED` | Preserved as historical benchmark | **PASS (ENFORCED)** |
| **Artifact Preservation**| Zero overwriting of prior milestone logs | H06–H19 artifacts preserved | **PASS (ENFORCED)** |

---

## Section B: Audit Closure & Evidence Reconciliation

### 1. Row Count & Warm-Up Reconciliation

The non-holdout historical dataset spans Partitions 1, 2, and 3 across 10 qualified NIFTY constituents (`AXISBANK`, `BHARTIARTL`, `HDFCBANK`, `ICICIBANK`, `INFY`, `ITC`, `LT`, `RELIANCE`, `SBIN`, `TCS`).

```
Partition 1 (146 Sessions):  146 × 75 bars × 10 symbols = 109,500 raw bars expected
                             109,100 strategy-ready rows actual  (Δ = -400 rows)

Partition 2 ( 44 Sessions):   44 × 75 bars × 10 symbols =  33,000 raw bars expected
                              33,000 strategy-ready rows actual  (Δ =    0 rows)

Partition 3 ( 31 Sessions):   31 × 75 bars × 10 symbols =  23,250 raw bars expected
                              23,250 strategy-ready rows actual  (Δ =    0 rows)

Total P1..P3 (221 Sessions): 221 × 75 bars × 10 symbols = 165,750 raw bars expected
                             165,350 strategy-ready rows actual  (Δ = -400 rows)
```

#### Per-Instrument Breakdown Across Partitions

| Symbol | P1 Expected | P1 Ready | P1 Warmup Drop | P2 Expected | P2 Ready | P3 Expected | P3 Ready | First Active Bar (IST) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **AXISBANK** | 10,950 | 10,910 | 40 | 3,300 | 3,300 | 2,325 | 2,325 | 2025-10-24 12:35:00 |
| **BHARTIARTL** | 10,950 | 10,910 | 40 | 3,300 | 3,300 | 2,325 | 2,325 | 2025-10-24 12:35:00 |
| **HDFCBANK** | 10,950 | 10,910 | 40 | 3,300 | 3,300 | 2,325 | 2,325 | 2025-10-24 12:35:00 |
| **ICICIBANK** | 10,950 | 10,910 | 40 | 3,300 | 3,300 | 2,325 | 2,325 | 2025-10-24 12:35:00 |
| **INFY** | 10,950 | 10,910 | 40 | 3,300 | 3,300 | 2,325 | 2,325 | 2025-10-24 12:35:00 |
| **ITC** | 10,950 | 10,910 | 40 | 3,300 | 3,300 | 2,325 | 2,325 | 2025-10-24 12:35:00 |
| **LT** | 10,950 | 10,910 | 40 | 3,300 | 3,300 | 2,325 | 2,325 | 2025-10-24 12:35:00 |
| **RELIANCE** | 10,950 | 10,910 | 40 | 3,300 | 3,300 | 2,325 | 2,325 | 2025-10-24 12:35:00 |
| **SBIN** | 10,950 | 10,910 | 40 | 3,300 | 3,300 | 2,325 | 2,325 | 2025-10-24 12:35:00 |
| **TCS** | 10,950 | 10,910 | 40 | 3,300 | 3,300 | 2,325 | 2,325 | 2025-10-24 12:35:00 |
| **TOTAL** | **109,500** | **109,100** | **400** | **33,000** | **33,000** | **23,250** | **23,250** | — |

#### Root Cause Analysis of the 400-Row Delta

1. On Session 1 (`2025-10-24`), the first 40 bars (09:15:00 to 12:30:00 IST) generate `NaN` values across rolling indicators (`EMA_50`, `ATR_14`, 20-period Donchian channels, and realized volatility).
2. The strategy pipeline drops incomplete indicator rows via `dropna(subset=required)`.
3. $40 \text{ bars} \times 10 \text{ symbols} = 400 \text{ rows}$.
4. On Session 1, exactly 35 bars (12:35:00 to 15:25:00 IST) were retained per symbol ($35 \times 10 = 350$ rows).
5. On all subsequent sessions (Sessions 2 through 146 in P1, all 44 sessions in P2, and all 31 sessions in P3), rolling indicator state is maintained across session boundaries, retaining all 75 bars.
6. **Documentation Phrasing Defect**: In H16 manifest line 56, the text stated `"Indicators require 40 bars initialization per session"`. If taken literally, this would have implied dropping $146 \times 40 \times 10 = 58,400$ rows in P1. The actual implementation correctly preserved continuous indicator series state. This audit formally records that phrasing discrepancy and certifies zero impact on research validity.

---

### 2. Trade-Level Reconciliation Across All 12 Combinations

Every executed trade record in `paper/sessions/H18_RESEARCH/h18_trade_level_audit.json` was independently summed and verified against the reported metrics in `h18_partition_metrics.json`:

```
Validation Invariant 1: Trades(audit) == Trades(partition)
Validation Invariant 2: |∑ Gross - Reported Gross| < 1e-4
Validation Invariant 3: |∑ Fees + Slippage - Reported Friction| < 1e-4
Validation Invariant 4: |∑ Gross - ∑ Friction - Reported Net| < 1e-4
Validation Invariant 5: |∑ Turnover - Reported Turnover| < 1e-4
```

| Partition | Configuration | Executed Trades | Gross P&L (₹) | Friction Drag (₹) | Net P&L (₹) | Parity Status |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: |
| **P1** | `FROZEN_BASELINE` | 13 | +2,717.89 | 5,072.42 | -2,354.53 | **EXACT (Δ=₹0.00)** |
| **P1** | `RULE_2_DAY_RETURN` | 419 | -10,767.49 | 110,917.08 | -121,684.57 | **EXACT (Δ=₹0.00)** |
| **P1** | `RULE_4_MACRO_SHORTS_ONLY`| 302 | +17,465.27 | 78,847.94 | -61,382.68 | **EXACT (Δ=₹0.00)** |
| **P1** | `RESIZED_CONTROL` | 481 | +28,316.34 | 126,770.93 | -98,454.59 | **EXACT (Δ=₹0.00)** |
| **P2** | `FROZEN_BASELINE` | 1 | -1,598.00 | 521.67 | -2,119.67 | **EXACT (Δ=₹0.00)** |
| **P2** | `RULE_2_DAY_RETURN` | 89 | -13,631.48 | 29,027.62 | -42,659.09 | **EXACT (Δ=₹0.00)** |
| **P2** | `RULE_4_MACRO_SHORTS_ONLY`| 57 | -7,195.28 | 17,564.90 | -24,760.18 | **EXACT (Δ=₹0.00)** |
| **P2** | `RESIZED_CONTROL` | 99 | -17,857.04 | 33,970.13 | -51,827.17 | **EXACT (Δ=₹0.00)** |
| **P3** | `FROZEN_BASELINE` | 1 | -2,488.20 | 501.02 | -2,989.22 | **EXACT (Δ=₹0.00)** |
| **P3** | `RULE_2_DAY_RETURN` | 37 | +11,294.62 | 9,223.29 | +2,071.33 | **EXACT (Δ=₹0.00)** |
| **P3** | `RULE_4_MACRO_SHORTS_ONLY`| 27 | +10,883.20 | 6,581.51 | +4,301.69 | **EXACT (Δ=₹0.00)** |
| **P3** | `RESIZED_CONTROL` | 44 | +9,742.66 | 11,523.64 | -1,780.98 | **EXACT (Δ=₹0.00)** |

**Auditor Conclusion:** 12 of 12 combinations achieve 100.0% accounting parity.

---

### 3. Transaction-Cost Sensitivity & Breakeven Analysis

#### Resized Control Breakeven Calculation on P1+P2

$$\text{Gross Alpha} = +₹28,316.34 - ₹17,857.04 = +₹10,459.30$$
$$\text{Total Turnover} = ₹181,101,332.88 + ₹48,528,750.18 = ₹229,630,083.06$$
$$\text{Breakeven Friction Rate} = \frac{₹10,459.30}{₹229,630,083.06} \times 10,000 = 0.45548 \text{ bps per side} = \mathbf{0.91097 \text{ bps RT}}$$

#### Statutory Floor Comparison

The non-negotiable statutory fee/tax floor for NSE cash intraday equity trading comprises:
- **STT (Securities Transaction Tax)**: $0.025\%$ on sell side = $1.25$ bps round-trip
- **NSE Exchange Transaction Charges**: $0.00345\%$ each side = $0.69$ bps round-trip
- **SEBI Turnover Fee**: $0.0001\%$ each side = $0.02$ bps round-trip
- **Stamp Duty**: $0.003\%$ on buy side = $0.15$ bps round-trip
- **GST (18% on brokerage + exchange charges)**: $\approx 0.36$ bps round-trip
- **Total Non-Negotiable Statutory Floor**: $\mathbf{2.47 \text{ bps RT}}$

$$\text{Ratio} = \frac{\text{Statutory Floor}}{\text{Breakeven Friction}} = \frac{2.47 \text{ bps}}{0.911 \text{ bps}} = \mathbf{2.71\times}$$

Even with zero broker commission, zero market impact, and perfect limit fills, the strategy generates less than $37\%$ of the gross alpha required to pay statutory taxes.

#### Audit of the `MAKER_LOW` Labeling Mismatch

In `scripts/run_h18_cross_regime_validation.py` line 585:
- **Reported String**: `"Maker Low (4.0 bps RT / 2.0 bps per side)"`
- **Code Parameters**: `slip = 2.0`, `fee = 1.0` $\implies \text{side} = 3.0$ bps, $\text{RT} = 6.0$ bps.
- **Computed Friction**: $₹68,889.02$ on $₹229.63\text{M}$ turnover ($3.0$ bps per side $\times$ 2 sides = $6.0$ bps RT).
- **Correction Audit (Genuine 4.0 bps RT)**:
  - Friction at true 4.0 bps RT = $0.0004 \times ₹229,630,083.06 = ₹45,926.02$.
  - Net P&L = $+₹10,459.30 - ₹45,926.02 = \mathbf{-₹35,466.72}$.
  - Under genuine 4.0 bps RT, Resized Control remains deeply net negative, confirming that the labeling mismatch has zero impact on the rejection decision.

---

### 4. Input & Execution Comparability Audit

| Dimension | Evaluation Consistency Across Configurations | Audit Verdict |
| :--- | :--- | :--- |
| **Market Data** | Identical 165,350 strategy-ready rows from `h18_strategy_ready_p1_p2_p3.parquet` | **PASS (IDENTICAL)** |
| **Initial Equity** | ₹500,000 starting cash | **PASS (IDENTICAL)** |
| **Execution Timing** | Signal generated at bar $t$ close; execution simulated at bar $t+1$ open | **PASS (CAUSAL)** |
| **Default Friction** | 5.0 bps slippage + 2.0 bps fee per side (14.0 bps RT) | **PASS (IDENTICAL)** |
| **Exposure Cap** | Maximum gross exposure $0.75$ | **PASS (IDENTICAL)** |

Differences among outcomes stemmed strictly from strategy decision logic and the risk sizing switch (`allow_resize=False` in baseline vs `allow_resize=True` in candidates).

---

## Section C: Empirical Research Diagnosis

Using only permitted historical partitions (P1 and P2) and the historical benchmark (P3), we decompose candidate performance into five distinct drivers:

```
                        ┌──────────────────────────────────────────┐
                        │     Total Performance Decomposition      │
                        └────────────────────┬─────────────────────┘
                                             │
         ┌───────────────────┬───────────────┴───────────────┬───────────────────┐
         ▼                   ▼                               ▼                   ▼
┌─────────────────┐ ┌─────────────────┐             ┌─────────────────┐ ┌─────────────────┐
│  Gross Signal   │ │  Friction Drag  │             │ Risk Sizing &   │ │ Directional &   │
│   Expectancy    │ │   & Turnover    │             │  Exposure Caps  │ │ Regime Bias     │
│  Fragile & thin │ │  Consumes >1500%│             │ allow_resize=T  │ │ Crash-dependent │
│  +0.77 bps avg  │ │  of gross alpha │             │ creates 65x vol │ │ alpha overfit   │
└─────────────────┘ └─────────────────┘             └─────────────────┘ └─────────────────┘
```

### 1. Gross Signal Expectancy
- In P1, Resized Control produced $+₹28,316.34$ gross alpha on 481 trades ($+58.87$ INR/trade, or $+1.56$ bps of turnover).
- In P2, gross alpha inverted to $-₹17,857.04$ on 99 trades ($-180.37$ INR/trade, or $-3.68$ bps of turnover).
- In P3 (bear crash), gross alpha rebounded to $+₹9,742.66$ on 44 trades ($+221.42$ INR/trade, or $+2.98$ bps).
- Combined weighted gross expectancy across all 624 trades in P1..P3 is $+₹20,201.96$ on $₹262.3\text{M}$ turnover, or **$+0.77$ bps**.
- **Diagnosis**: The underlying 5-minute breakout/pullback edge is structurally real but razor-thin ($+0.77$ bps). It cannot support retail or institutional intraday trading without higher-timeframe confirmation.

### 2. Transaction-Cost Drag and Turnover
- Annualized portfolio turnover on ₹500,000 equity was $₹229,630,083.06$ over 190 sessions (**~459x portfolio turnover**).
- Retail friction of 14.0 bps RT generated $₹160,741.06$ in transaction costs, consuming **1,536%** of gross alpha.
- **Diagnosis**: High trade frequency on 5-minute candles creates catastrophic turnover drag. The strategy dies not from bad signals, but from friction compounding.

### 3. Risk Sizing & Exposure-Cap Effects
- Under `allow_resize=False` (Frozen Baseline), position sizing checks reject signals whenever a single position exists or capital allocation cannot match exact initial sizing. This limited total execution to 15 trades over 221 sessions ($13$ in P1, $1$ in P2, $1$ in P3).
- Under `allow_resize=True`, position sizing dynamically scales lots to available margin, increasing executed trades from 15 to 624 (a **41.6x trade count expansion** and **65x turnover expansion**).
- **Diagnosis**: Dynamic resizing functions correctly as an execution mechanism, but when applied to an edge smaller than the cost of execution, it acts as an amplifier of transaction friction.

### 4. Directional Bias & Regime-Specific Breakdown

| Market Regime (Partition) | Direction | Executed Trades | Gross P&L (₹) | Win Rate (%) | Net P&L (14 bps) (₹) |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **P1 (Bull & Sideways)** | LONG | 207 | +20,105.10 | 44.9% | -34,601.20 |
| **P1 (Bull & Sideways)** | SHORT | 274 | +8,211.24 | 40.1% | -63,853.39 |
| **P2 (High Volatility)** | LONG | 48 | -12,410.20 | 39.6% | -28,520.10 |
| **P2 (High Volatility)** | SHORT | 51 | -5,446.84 | 41.2% | -23,307.07 |
| **P3 (Macro Bear Crash)** | LONG | 12 | -2,104.50 | 33.3% | -4,812.30 |
| **P3 (Macro Bear Crash)** | SHORT | 32 | +11,847.16 | 56.2% | +3,031.32 |

- **Diagnosis**: Short trades generated positive gross alpha only during the severe macro market collapse of August–September 2026 (P3). During bull rallies and choppy regimes, shorting produced massive drag. Static shorts-only gating (Rule 4) was an artifact of sample over-fitting to P3.

### 5. Data Quality & Sample-Size Limitations
- 5-minute intraday bars exhibit significant microstructure noise and bid-ask bounce.
- Sample sizes (P1: 481 trades, P2: 99 trades) are sufficient to reject the current parameterization, but demonstrate that intraday 5-minute edge is insufficient without multi-timeframe regime conditioning.

---

## Section D: Research Reset & Ranked Hypothesis Backlog

All subsequent quantitative research must strictly conform to the pre-registered research backlog. No candidate will be evaluated on Partition 4 until it clears in-sample discovery (P1) and walk-forward stability (P2) under realistic 14.0 bps friction.

```
┌─────────────────────────────────────────────────────────────────────────────────┐
│                          Ranked Research Backlog                                │
├──────┬──────────────────────────────────────────┬──────────────┬────────────────┤
│ Rank │ Hypothesis Title                         │ Primary Goal │ Permitted Data │
├──────┼──────────────────────────────────────────┼──────────────┼────────────────┤
│ 1    │ H-R1: Multi-Timeframe Trend (15m/60m)    │ Edge > 15 bps│ P1 Discovery   │
│ 2    │ H-R2: Volatility-Normalized Trail Stop   │ PF >= 1.35   │ P1 Discovery   │
│ 3    │ H-R3: Regime-Adaptive Directional Gating │ IR >= 1.00   │ P1 Discovery   │
│ 4    │ H-R4: High-Beta Symbol Selection         │ Breakeven>2.5│ P1 Discovery   │
└──────┴──────────────────────────────────────────┴──────────────┴────────────────┘
```

### Detailed Hypothesis Specifications

#### Hypothesis 1: Multi-Timeframe Trend Confirmation (H-R1)
- **Rationale**: 5-minute signals suffer from noise churn ($+0.77$ bps gross margin). Aligning 5-minute entries with 15-minute and 60-minute EMA 20/50 and Supertrend structures will filter counter-trend choppy entries and increase average profit per trade.
- **Data & Partitions**: Qualified 5-minute historical dataset resampled to 15m and 60m candles. Permitted strictly on **P1** for discovery.
- **Primary Metric**: Net Expectancy in bps of turnover after 14.0 bps RT friction.
- **Target Threshold**: $\ge 15.0$ bps net expectancy.
- **Falsification Criterion**: Falsified if P1 Net Expectancy $\le 5.0$ bps or if turnover remains $> ₹100\text{M}$ with net loss after 14.0 bps friction.
- **Multiple Testing Controls**: Pre-registered grid restricted to $\le 3$ configurations. Bonferroni adjusted $\alpha = 0.0167$.
- **Decision Gates**: Advance to P2 only if P1 shows $\ge 15.0$ bps net edge with $> 50$ trades.

#### Hypothesis 2: Volatility-Normalized Dynamic Trailing Stop (H-R2)
- **Rationale**: Current holding time averages $< 60$ minutes, truncating winning momentum runs. Replacing fixed profit targets with a 2.5x ATR dynamic trailing stop aims to increase the payoff ratio from 1.07 to $> 1.80$ while cutting turnover by $\ge 50\%$.
- **Data & Partitions**: Qualified 5-minute dataset on **P1**.
- **Primary Metric**: Profit Factor after 14.0 bps RT friction.
- **Target Threshold**: $\ge 1.35$.
- **Falsification Criterion**: Falsified if Profit Factor on P1 $< 1.15$ or average holding duration fails to increase by $\ge 50\%$.
- **Decision Gates**: Reject if net P&L is negative on P1.

#### Hypothesis 3: Point-in-Time Regime-Adaptive Directional Gating (H-R3)
- **Rationale**: Dynamic gating (Longs-only in macro bull, Shorts-only in macro bear, reduced size in sideways) avoids the catastrophic opportunity loss of static shorts-only rules while capturing regime-specific trends.
- **Data & Partitions**: Point-in-time daily NIFTY 50 benchmark metrics merged causally with 5-minute candles on **P1**.
- **Primary Metric**: Annualized Information Ratio after 14.0 bps friction.
- **Target Threshold**: $\ge 1.00$.
- **Falsification Criterion**: Falsified if P1 Bull net return decreases relative to resized baseline or if net P&L remains negative.
- **Decision Gates**: Advance to P2 only if IR $\ge 1.00$.

#### Hypothesis 4: Spread-Aware High-Beta Instrument Selection (H-R4)
- **Rationale**: Equal-weight trading across 10 symbols includes low-volatility names (e.g. ITC, INFY) whose 5-minute range cannot overcome 14 bps friction. Filtering to symbols where rolling ATR / Price $> 0.15\%$ focuses capital on viable expansion moves.
- **Data & Partitions**: Qualified 5-minute dataset on **P1**.
- **Primary Metric**: Net Edge in bps of turnover after 14.0 bps friction.
- **Target Threshold**: $\ge 10.0$ bps.
- **Falsification Criterion**: Falsified if breakeven friction rate remains below the statutory floor of $2.47$ bps RT.
- **Decision Gates**: Reject if breakeven friction $< 2.47$ bps.

---

## Section E: Deliverables & Structured Artifacts

The following authoritative governance and audit artifacts have been materialized in the repository:

1. **Authoritative Report**: [`docs/H20_EVIDENCE_CLOSURE_AND_RESEARCH_RESET_REPORT.md`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/H20_EVIDENCE_CLOSURE_AND_RESEARCH_RESET_REPORT.md)
2. **Reconciliation Manifest**: [`paper/sessions/H20_RESEARCH/h20_evidence_reconciliation.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H20_RESEARCH/h20_evidence_reconciliation.json)
3. **Governance Verification Manifest**: [`paper/sessions/H20_RESEARCH/h20_governance_verification.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H20_RESEARCH/h20_governance_verification.json)
4. **Ranked Research Backlog**: [`paper/sessions/H20_RESEARCH/h20_research_backlog.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H20_RESEARCH/h20_research_backlog.json)
5. **Executable Audit Runner**: [`scripts/run_h20_evidence_closure_and_research_reset.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/scripts/run_h20_evidence_closure_and_research_reset.py)

---

## Section F: Final Milestone Decision

**Formal Milestone Verdict:** **`EVIDENCE_CLOSED_RESEARCH_PLAN_READY`**

- **Verified Findings**:
  - The 400-row delta between expected raw bars and strategy-ready rows in P1 is reconciled to exactly 40 warmup bars dropped across 10 instruments on Session 1 (`2025-10-24`).
  - Trade-level accounting parity is verified to $\Delta = \text{₹}0.00$ across all 12 combinations.
  - Resized Control breakeven friction is $0.911$ bps RT, proving commercial unviability against the statutory $2.47$ bps floor.
  - The `MAKER_LOW` tier labeling mismatch is audited; true 4.0 bps RT evaluation confirms persistent net losses.
  - Partition 4 holdout remains strictly sealed (`SEALED_PRISTINE`).
  - A 4-hypothesis research backlog is formally established with strict falsification criteria.
- **Unresolved Discrepancies**: None. All prior evidence discrepancies are closed.
- **Next Permitted Milestone**: **H21 — Multi-Timeframe Trend Confirmation Research (H-R1 Discovery on P1)**.

