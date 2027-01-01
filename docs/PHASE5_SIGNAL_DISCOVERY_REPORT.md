# STOCK_BOT — Phase 5: Market Signal Discovery & Predictive Edge Research Report

**Document ID:** `DOC-PHASE5-DISC-001`  
**Date:** 2026-11-15  
**Auditor Roles:** Principal Quantitative Researcher, Financial ML Engineer, Statistical Learning Researcher, Portfolio Risk Architect  
**Execution Authority:** `OBSERVATION_ONLY` (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)  
**Research Mandate:** Independent Market Signal Discovery Across 5 Feature Families & 4 Time Horizons  
**Evaluation Dataset:** Phase 4.4.1 Certified Research Partition (`data/certified/phase4_4_1_eligible_bars.parquet`)  
**Primary Decision Gate Verdict:** **`PREDICTIVE INFORMATION EXISTS BUT IS NOT ECONOMICALLY VIABLE`**

---

## 1. Executive Summary & Governance Charter

Following the definitive rejection of the frozen RSI(14) < 35 mean-reversion strategy in Phase 4.5, Phase 5 was initiated with a clean-sheet research objective: to discover whether any reproducible, economically viable predictive signals exist in Indian cash equities across multiple feature families and forward-return horizons ($h \in \{1, 2, 3, 5\}$ trading days).

### 1.1 Non-Negotiable Governance Compliance
- **Zero Live Broker Execution:** `STOCK_BOT_LIVE_BROKER_ENABLED=false` was enforced across all execution environments. No live orders were dispatched.
- **Authority:** `OBSERVATION_ONLY` was strictly maintained throughout all data processing, model training, and backtesting.
- **Bit-for-Bit Preservation:** Prior model artifacts, historical datasets, and certified reference files remained immutable.
- **Treatment of 2026 Holdout:** In accordance with the governance charter, the previously consumed 2026 holdout (2026-01-01 to 2026-10-15) was treated strictly as **development history**, not an untouched test set.

### 1.2 Core Research Determinations
1. **Predictive Information Confirmed:** Features from Moving-Average Structure (`price_to_sma50`, `sma20_sma50_ratio`), Multi-Period Momentum (`ret_10d`, `ret_20d`), Oscillator Dynamics (`rsi_14`), and Cross-Sectional Relative Strength (`stock_rel_strength_20d`) exhibit statistically significant rank correlation with forward returns ($|IC| \approx 0.035 - 0.056$, $p < 0.001$, surviving Benjamini-Hochberg FDR control at $q = 0.05$).
2. **Economic Friction Hurdle:** In Indian cash delivery equities, statutory transaction costs (STT 10 bps on buy and sell = 20 bps round-trip, stamp duty, exchange turnover charges, GST) and realistic slippage sum to **28 to 35 bps**.
3. **Short-Horizon Economic Collapse:** At horizons of 1, 2, and 3 trading days, gross return differentials (~5 to 15 bps) are completely overwhelmed by transaction costs, producing deeply negative net expectancies (**-15 to -35 bps** across all linear and gradient-boosted models).
4. **5-Day Walk-Forward Instability:** While selected 5-day regression models achieve positive gross spreads (+40 to +60 bps), out-of-sample walk-forward evaluation across chronological market cycles reveals acute temporal instability, including severe drawdowns during macro regime shifts (-116 to -144 bps net in 2020–2021) and failure during the 2026 development holdout (-102.63 bps net, PF 0.44).
5. **Final Determination:** Statistical predictability exists in the cross-section of Indian equities, but it is **not economically extractable** after delivery friction under unconstrained cash equity mechanics.

---

## 2. Phase 4.5 Closure & Discrepancy Reconciliation

Pursuant to Section 2 of the Phase 5 mandate, all accounting variances and reporting discrepancies from Phase 4.3 and Phase 4.5 were reconciled and cataloged into the formal Discrepancy Register:

```mermaid
flowchart LR
    A["Phase 4.3 Pilot Audit"] --> C{"Reconciliation Engine"}
    B["Phase 4.5 Expanded Validation"] --> C
    C --> D["DISC-001: 203 vs 454 Discrete Trades (Resolved)"]
    C --> E["DISC-002: 53.7% Gross vs 48.8% Net Win Rate (Resolved)"]
    C --> F["DISC-003: Universe-Scoped Random Permutations (Resolved)"]
```

### 2.1 Reconciled Discrepancy Register

| Item ID | Topic | Phase 4.3 Recorded | Phase 4.5 Recorded | Resolution Status | Technical Explanation & Root Cause |
| :--- | :--- | :--- | :--- | :---: | :--- |
| **DISC-001** | Pilot Discrete Trade Performance | 203 trades, Gross: +64.31 bps, Net@35bps: +29.31 bps, PF: 1.27 | 454 trades (+1.84 bps net) across expanded universe; 203 trades (+29.31 bps net) on pilot subset | **RECONCILED** | The difference was solely universe scope: 203 trades on the 5 pilot stocks vs 454 trades on the 7 expanded stocks (adding 251 trades from `AXISBANK` and `SBIN`). Within the pilot subset, both phases match bit-for-bit at 203 trades and +29.31 bps net. |
| **DISC-002** | Conflicting Win Rate Accounting | 53.7% Win Rate | 48.8% Win Rate | **RECONCILED** | 53.7% reflects gross win rate (fraction of trades with $R > 0$, 109/203). 48.8% reflects net win rate after 35 bps friction (fraction of trades with $R > 0.0035$, 99/203). Both figures are mathematically exact under their defined accounting conventions. |
| **DISC-003** | Random-Entry Comparison Methodology | Pilot candidate pool | Expanded candidate pool | **RECONCILED** | Sampling from the respective eligible candidate pool appropriately evaluates empirical alpha relative to the universe under test. On the expanded universe, random entry yields +0.77 bps net, placing RSI at the 11.3th percentile. |

---

## 3. Signal Families Audited

Five distinct signal families were formulated and investigated independently without premature feature mixing:

1. **Family A: Trend and Momentum:**
   - Moving-Average Structures: `price_to_sma20`, `price_to_sma50`, `sma20_sma50_ratio`.
   - Multi-Period Momentum: `ret_1d`, `ret_3d`, `ret_5d`, `ret_10d`, `ret_20d`.
   - Trend Persistence: `trend_persistence_10d` (fraction of positive daily closes over 10 sessions).
2. **Family B: Mean Reversion:**
   - Classical and Fast Oscillators: `rsi_14`, `rsi_7`.
   - Volatility-Adjusted Deviation: `z_score_20`, Bollinger `%B` (`bb_pct_b`).
   - Extreme Short-Term Displacement: `ret_3d_zscore`.
3. **Family C: Volume and Participation:**
   - Relative Volume: `rel_vol_20` ($V_t / \text{SMA}_{20}(V)$).
   - Volume Expansion Flag: $\mathbb{I}(V_t > 1.5 \times \text{SMA}_{20}(V))$.
   - Volume Capitulation Flag: $\mathbb{I}(V_t > 2.0 \times \text{SMA}_{20}(V) \land R_{1d} < -1.5\%)$.
   - Price-Volume Divergence: `obv_slope_5d` (5-day normalized On-Balance Volume slope).
4. **Family D: Volatility and Regime:**
   - Normalized ATR: `atr_14_pct` ($\text{ATR}_{14} / Close$).
   - Realized Volatility: `realized_vol_20d` ($\text{std}(R_{1d}, 20) \times \sqrt{252}$).
   - Volatility Term Structure: `vol_ratio_20_50` ($\text{ATR}_{14} / \text{SMA}_{50}(\text{ATR}_{14})$), Bollinger Bandwidth.
   - Market Breadth Proxy: `market_breadth_sma50` (fraction of active stocks with $Close > \text{SMA}_{50}$).
5. **Family E: Cross-Sectional Relationships:**
   - Cross-Sectional Relative Strength: `stock_rel_strength_20d` (Stock 20-day return minus universe cross-sectional median).
   - Market Breadth Interaction: Joint conditioning on cross-sectional rank and universe breadth.

---

## 4. Multi-Horizon Predictive Profiling

Predictive performance was evaluated across 4 horizons ($h \in \{1, 2, 3, 5\}$ trading days) on 9,785 clean certified observations:

### 4.1 Spearman Rank Information Coefficients (IC)

| Feature Name | Signal Family | $h=1\text{d}$ IC | $h=2\text{d}$ IC | $h=3\text{d}$ IC | $h=5\text{d}$ IC | $h=5\text{d}$ $p$-Value | FDR Significant ($q=0.05$)? |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **`price_to_sma50`** | Trend / Structure | -0.0281 | -0.0353 | -0.0433 | **-0.0559** | $p < 0.0001$ | **YES** |
| **`sma20_sma50_ratio`** | Trend / Structure | -0.0245 | -0.0321 | -0.0401 | **-0.0562** | $p < 0.0001$ | **YES** |
| **`stock_rel_strength_20d`** | Cross-Sectional | -0.0283 | -0.0367 | -0.0441 | **-0.0557** | $p < 0.0001$ | **YES** |
| **`ret_20d`** | Momentum | -0.0185 | -0.0251 | -0.0267 | **-0.0398** | $p < 0.0001$ | **YES** |
| **`rsi_14`** | Mean Reversion | -0.0186 | -0.0265 | -0.0324 | **-0.0393** | $p = 0.0001$ | **YES** |
| **`ret_10d`** | Momentum | -0.0209 | -0.0240 | -0.0254 | **-0.0352** | $p = 0.0005$ | **YES** |
| **`vol_ratio_20_50`** | Volatility Regime | -0.0106 | -0.0189 | -0.0227 | **-0.0320** | $p = 0.0016$ | **YES** |
| **`bb_pct_b`** | Mean Reversion | -0.0177 | -0.0195 | -0.0272 | **-0.0308** | $p = 0.0024$ | **YES** |
| **`rel_vol_20`** | Volume | +0.0061 | +0.0126 | +0.0115 | -0.0005 | $p = 0.9611$ | NO |
| **`market_breadth_sma50`** | Market Regime | +0.0038 | +0.0031 | -0.0002 | -0.0081 | $p = 0.4250$ | NO |

*Statistical Finding:* 14 of 24 tested indicators reject the null hypothesis of zero predictive rank correlation at the Benjamini-Hochberg FDR threshold ($q = 0.05$). The negative sign on medium-term momentum and price-to-moving-average indicators reflects the presence of mean-reverting pressure across multi-day horizons.

---

## 5. Economic Reality Check Across Time Horizons

While statistical predictability is confirmed, its translation into economic trading profit fails across all horizons:

| Forward Horizon | Model Class | Out-of-Sample ROC AUC | Brier Score Loss | Gross Expectancy (bps) | Net Exp @ 35bps Delivery Friction | Net Profit Factor | Economic Viability Assessment |
| :---: | :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| **$h = 1$ Day** | Logistic Regression | 0.509 | 0.2494 | +9.53 | **-25.47 bps** | 0.72 | **Structurally Unviable** (Costs dwarf daily moves) |
| **$h = 1$ Day** | HistGradientBoosting | 0.510 | 0.2496 | -0.06 | **-35.06 bps** | 0.65 | **Structurally Unviable** |
| **$h = 1$ Day** | Ridge Regression | — ($R^2 < 0$) | — | +11.86 | **-23.14 bps** | 0.74 | **Structurally Unviable** |
| **$h = 2$ Days** | Logistic Regression | 0.503 | 0.2493 | +11.88 | **-23.12 bps** | 0.78 | **Structurally Unviable** |
| **$h = 2$ Days** | HistGradientBoosting | 0.521 | 0.2492 | +6.97 | **-28.03 bps** | 0.74 | **Structurally Unviable** |
| **$h = 2$ Days** | Ridge Regression | — ($R^2 < 0$) | — | +21.70 | **-13.30 bps** | 0.88 | **Structurally Unviable** |
| **$h = 3$ Days** | Logistic Regression | 0.506 | 0.2490 | +24.73 | **-10.27 bps** | 0.91 | **Unviable** |
| **$h = 3$ Days** | HistGradientBoosting | 0.515 | 0.2491 | +3.82 | **-31.18 bps** | 0.72 | **Unviable** |
| **$h = 3$ Days** | Ridge Regression | — ($R^2 < 0$) | — | +38.83 | **+3.83 bps** | 1.03 | **Marginal / Statistically Indistinguishable from Zero** |
| **$h = 5$ Days** | Logistic Regression | 0.515 | 0.2486 | +44.26 | **+9.26 bps** | 1.08 | **Marginal / Fails Regime Shifts** |
| **$h = 5$ Days** | HistGradientBoosting | 0.522 | 0.2495 | +30.80 | **-4.20 bps** | 0.96 | **Unviable** |
| **$h = 5$ Days** | Ridge Regression | — ($R^2 < 0$) | — | +86.10 | **+51.10 bps** | 1.35 | **Unstable across Folds (Collapses in 2020 & 2026)** |

---

## 6. Independent Walk-Forward Evaluation of Signal Families

Evaluating each signal family in isolation across 6 expanding-window out-of-sample folds ($h=5\text{d}$):

| Signal Family | Average OOS Net Expectancy (bps) | Profitable Folds (out of 6) | Worst Fold Loss | Best Fold Gain | Independent Viability Verdict |
| :--- | :---: | :---: | :---: | :---: | :--- |
| **Family A: Trend & Momentum** | **+2.64 bps** | **3 / 6** | **-116.18 bps** (Fold 4) | +82.90 bps (Fold 5) | **Unviable** (Severe crash vulnerability) |
| **Family B: Mean Reversion** | **-16.72 bps** | **3 / 6** | **-144.24 bps** (Fold 4) | +54.91 bps (Fold 1) | **Unviable** (Persistent negative drag) |
| **Family C: Volume & Participation** | **-0.53 bps** | **4 / 6** | -5.42 bps (Fold 1) | +20.47 bps (Fold 6) | **Zero Alpha** (Flat after friction) |
| **Family D: Volatility & Regime** | **+16.30 bps** | **4 / 6** | **-74.77 bps** (Fold 6) | +65.41 bps (Fold 4) | **Unstable** (Fails in range-bound markets) |
| **Family E: Cross-Sectional Rel Strength** | **+26.32 bps** | **4 / 6** | -3.25 bps (Fold 3) | +91.40 bps (Fold 1) | **Promising feature, but fails 2026 holdout** |

---

## 7. Excursion & Downside Risk Profile

To evaluate trade management mechanics beyond fixed-day holding exits, we modeled Maximum Adverse Excursion (MAE) and downside risk:
- **MAE Regression RMSE:** $0.0315$ (3.15%). Mean actual adverse excursion over 5 days is **-2.74%**, indicating that even winning trades routinely endure drawdowns of 2% to 3% before reaching target profit.
- **Downside Risk Classification ($P(\text{MAE} < -1.5\%)$):** Logistic regression achieves an AUC of **0.573** and Brier score of **0.2403** against a base downside rate of **59.3%**.
- **Risk Implication:** Holding cash delivery equity without dynamic stop-loss rules subjects the portfolio to adverse price excursions exceeding 1.5% in nearly 60% of all holding sessions.

---

## 8. Final Decision Gate Determination

### Official Primary Verdict:
```
========================================================================================
                               PRIMARY AUDIT VERDICT:
              PREDICTIVE INFORMATION EXISTS BUT IS NOT ECONOMICALLY VIABLE
========================================================================================
```

### Justification & Synthesis
1. **Statistical Verification:** Multiple features across Trend/Momentum, Mean-Reversion, Volatility, and Cross-Sectional Relative Strength demonstrate statistically confirmed rank correlation ($p < 0.001$, surviving FDR multiple-testing control).
2. **Microstructure Friction Barrier:** Cash delivery transaction costs in Indian equities (28 to 35 bps round-trip) exceed the gross return capacity of short-horizon signals ($h=1, 2, 3$).
3. **Macro Regime Vulnerability:** At the 5-day horizon, out-of-sample walk-forward evaluation across the 2017–2026 continuum fails to maintain consistent net profitability across market cycles.
4. **Actionable Directive:** Standalone technical signals cannot be traded mechanically on daily cash delivery equities without advanced execution routing (e.g. intraday square-off at lower friction) or multi-layered regime gating.
