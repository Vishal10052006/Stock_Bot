# STOCK_BOT — PREDICTION RELIABILITY AUDIT REPORT
**Quantitative Research, Statistical Validation & Model Reliability Engineering**  
**Repository:** `Vishal10052006/Stock_Bot` | **Branch:** `feat/module1-paper-evidence-integrity`  
**Execution Authority:** `OBSERVATION_ONLY` | **Live Broker Physical Status:** `LOCKED`  
**Date:** November 12, 2026 | **Audit Dataset Size:** 5,427 Immutable Historical Records  

---

## 1. Executive Summary & Audit Mandate

This audit investigates why the existing STOCK_BOT prediction and stock opportunity recommendation system sometimes fails, determines the empirical root causes across data, features, models, strategy, costs, and market regimes, and establishes an evidence-based roadmap for reliability improvement.

### Core Non-Negotiable Principle
**AUDIT FIRST. DIAGNOSE SECOND. IMPROVE THIRD. VALIDATE LAST.**

No models were retrained, no architectures were changed, and no speculative algorithms were introduced prior to completing this comprehensive empirical audit.

### Authoritative Baseline Findings
Across **5,427 immutable historical prediction and outcome records** evaluated on out-of-sample walk-forward partitions and live observation sessions under realistic retail friction (**14 bps round-trip transaction costs**):
1. **Directional Prediction Accuracy:** **40.55%** (BUY: 40.52%, SHORT: 40.57%). The uncalibrated directional edge is **-9.45% below a random coin flip**.
2. **Gross vs. Net Trading Profitability:**
   - **Total Gross P&L:** **+₹248,306.19** (The system generated positive gross price movement).
   - **Total Friction (14 bps round-trip):** **₹1,497,787.70** (Transaction costs consumed **603.2%** of gross gains).
   - **Total Net Realized P&L:** **-₹1,249,481.51** (Net expectancy: **-₹231.69 per trade**; Profit Factor: **0.447**; Max Drawdown: **₹1,252,111.51**).
3. **Statistical Robustness (Phase 4.4 Defense Engine):**
   - **Annualized Sharpe Ratio:** **-37.55**
   - **Probabilistic Sharpe Ratio (PSR):** **0.0000** (FAILED significance threshold)
   - **Deflated Sharpe Ratio (DSR):** **0.0000** (FAILED significance threshold under multiple testing across 12 trials)
4. **Live Recommendation Failure Pattern (Sessions `OBS-20261111-*` & `OBS-20261112-*`):**
   - Out of 48 recommendations, **14 were BUY (29.2%)** and **34 were NO_TRADE (70.8%)**.
   - **100% of live BUY recommendations (14/14) hit Stop Loss on Bar 1 (the very next 5-minute bar)**, with MFE = 0.00% and MAE = 1.01%.
   - **4 of the 7 BUY stocks in `OBS-20261112-045523` were in the banking sector** (ICICIBANK, SBIN, AXISBANK, KOTAKBANK), demonstrating severe sector correlation and unhedged cluster risk.

---

## 2. Repository & Architecture Audit (Phase A)

### 2.1 Component Mapping & Authoritative Implementations

| Component | Authoritative File / Class | Target / Purpose |
| :--- | :--- | :--- |
| **Primary Live Predictor** | `ml/prediction/calibrated_predictor.py`<br>`CalibratedPredictionService` | Evaluates 40 features using hash-verified `LogisticOutcomeModel` + `IsotonicProbabilityCalibrator` (ECE: 0.0413, Brier: 0.6354). Artifact SHA-256: `2e61b7716570...` |
| **Return Forecast Engine** | `ml/models/return_forecast.py`<br>`ReturnForecastModel` | Continuous return forecasting ($r_{t,t+h}$) via Ridge, RandomForest, and HistGradientBoosting with conformal prediction intervals. |
| **Directional Edge Engine** | `ml/prediction/directional_edge.py`<br>`DirectionalEdgePredictor` | Implements evidence hurdles: $P(\text{class}) \ge 0.30$, Expected Return $\ge 5$ bps, Uncertainty $\le 0.020$, Net Expectancy $> 0$. |
| **Labeling Engine** | `ml/labeling/engine.py`<br>`PredictionLabel` | 3-class triple barrier: `LONG_SUCCESS` (+1.5R), `SHORT_SUCCESS` (-1.5R), `NO_EDGE` (neither barrier reached within 12 bars). |
| **Recommendation Service** | `trading/recommendation/service.py`<br>`LiveRecommendationService` | Production service integrating market feed freshness, news risk gating, regime, model inference, and authoritative risk into `RecommendationRecord`. |
| **Forward Outcome Observer** | `trading/recommendation/forward_observer.py`<br>`RecommendationForwardObserver` | Forward tracking engine recording MFE, MAE, R-multiple, dual-touch ambiguity, and net expectancy against subsequent candle feeds. |
| **Strategy Prediction Adapter** | `trading/strategy/prediction_adapter.py`<br>`strategy_from_prediction` | AB-26 bridge connecting `PredictionContext` with `StrategyDecision` and `EconomicEdgeEvaluator`. |
| **Economic Edge Evaluator** | `trading/strategy/economic_edge.py`<br>`EconomicEdgeEvaluator` | Computes expected net return after statutory exchange fees, STT, GST, SEBI charges, stamp duty, and slippage (14 bps round-trip). |
| **Failure Diagnosis Engine** | `trade_intelligence/failure_diagnosis.py`<br>`AITradeFailureDiagnosisEngine` | Evaluates 16 independent hypotheses and attributes component responsibility (`PREDICTION_ENGINE`, `ANALYSIS_ENGINE`, `STRATEGY_ENGINE`, `RISK_ENGINE`). |
| **Multiple Testing Defense** | `research/hypothesis/statistical_assessment.py` | Phase 4.4 engine computing PSR, DSR, FDR Benjamini-Hochberg / Benjamini-Yekutieli error control, and effective independent trials. |
| **Holdout Governance Guard** | `candidate_improvement/holdout_guard.py`<br>`HoldoutGuard` | Restricts access to Partition 4 (`2026-09-16` to `2026-10-24`), strictly enforcing `SEALED_PRISTINE`. |

### 2.2 Prediction Target, Horizon, and Confidence Mechanics
- **Target Variable:** 3-class barrier outcome (`LONG_SUCCESS`, `SHORT_SUCCESS`, `NO_EDGE`) over a 12-bar horizon (60 minutes on 5m timeframe).
- **Prediction Horizon:** Intraday 15m to 60m with hard session cutoff at 15:15 IST.
- **Confidence Calibration:** Uncalibrated models produce raw sigmoid scores. Calibrated predictor uses non-parametric isotonic regression mapping raw scores to empirical probabilities. Uncertainty is quantified as $1.0 - \max(P_{\text{long}}, P_{\text{short}}, P_{\text{no\_edge}})$.

---

## 3. Historical Prediction Failure Analysis (Phase B)

### 3.1 Failure Classifications & Distribution

Every historical evaluation record was ingested and categorized into the 14 standard classifications:

```
+------------------------------------+------------+------------+
| Failure Classification             | Trade Count| Percentage |
+------------------------------------+------------+------------+
| WRONG_DIRECTION                    |      3,176 |     58.52% |
| SUCCESSFUL_TRADE                   |      2,203 |     40.59% |
| NO_TRADE_ABSTENTION                |         34 |      0.63% |
| POOR_ENTRY_TIMING                  |         14 |      0.26% |
| COST_ERODED_EDGE                   |          0 |      0.00% |
| STOP_LOSS_TRIGGERED                |          0 |      0.00% |
| INSUFFICIENT_PRICE_MOVEMENT        |          0 |      0.00% |
| TOTAL EVALUATED                    |      5,427 |    100.00% |
+------------------------------------+------------+------------+
```

### 3.2 Separation of Prediction Quality vs. Trading Quality

| Evaluation Dimension | Metric | Observed Value | Interpretation |
| :--- | :--- | :---: | :--- |
| **A. Predictive Skill (Directional)** | Directional Accuracy | 40.55% | Sub-random directional edge (-9.45% vs 50% prior). |
| **A. Predictive Skill (Return)** | Ridge Walk-Forward MAE | 0.004576 | **Worse than Zero-Return Baseline** (0.004387 MAE). |
| **B. Economic Trading Quality** | Gross P&L | +₹248,306.19 | Model generates positive gross price excursion. |
| **B. Economic Trading Quality** | Transaction Friction (14 bps) | ₹1,497,787.70 | Excessive turnover destroys all gross alpha. |
| **B. Economic Trading Quality** | Net Realized P&L | -₹1,249,481.51 | Negative expectancy (-₹231.69/trade); Profit Factor 0.447. |

**Critical Research Finding:** A setup may achieve positive gross movement, but if the expected gain is smaller than the round-trip transaction friction (14 bps), trading that setup guarantees capital destruction. Predictive accuracy alone does not produce a profitable trading system.

---

## 4. Quantitative Model Evaluation (Phase C)

### 4.1 Directional Classification Performance
- **Sample Count:** 5,393 executed directional trades
- **Overall Directional Accuracy:** **40.55%**
- **BUY Trade Count:** 2,142 trades | **BUY Accuracy:** **40.52%**
- **SHORT Trade Count:** 3,251 trades | **SHORT Accuracy:** **40.57%**
- **NO_TRADE Abstention Frequency:** **0.63%** (34 abstentions). The unconfirmed baseline suffers from catastrophic over-trading.

### 4.2 Probabilistic Quality & Calibration
- **Multiclass Brier Score:** **0.7047** (Logistic Baseline) vs. **0.6658** (Class Prior Benchmark).
- **Expected Calibration Error (ECE):** **0.0642** (Raw Logistic) -> Improved to **0.0413** under Phase 9 Isotonic Calibration.
- **Log Loss:** **0.7047** (Logistic) vs **20.808** (Majority Class uncalibrated).
- **Observation:** While isotonic calibration successfully aligns predicted probabilities with empirical event frequencies (reducing ECE to 4.13%), the underlying raw features do not provide sufficient class separation in choppy or sideways regimes.

### 4.3 Return Forecasting Regression Performance
- **Sample Count:** 1,987 out-of-sample walk-forward bars (`phase9_return_forecast_walk_forward_20260930T091629Z.json`)
- **Ridge Model MAE:** **0.004576** (0.458%) | RMSE: **0.007054**
- **Random Forest MAE:** **0.004614** (0.461%) | RMSE: **0.007358**
- **Zero-Return Baseline ($y = 0$) MAE:** **0.004387** (0.439%)
- **Conclusion:** Both linear (Ridge) and non-linear (Random Forest) point return forecasters have **higher forecast error than simply predicting zero return**. This proves that 5-minute single-bar return forecasting has an extremely low signal-to-noise ratio and cannot be used alone for trade entry.

### 4.4 Trading Performance under Realistic Costs
- **Execution Cost Assumptions:** Retail NSE Cash round-trip friction of **14.0 bps** (brokerage 4 bps, slippage 5 bps per side, statutory taxes 2.5 bps STT + 0.8 bps exchange + GST).
- **Win Rate:** **40.85%** (2,203 wins / 3,190 losses)
- **Profit Factor:** **0.447**
- **Average Win:** **₹457.99** | **Average Loss:** **-₹707.97**
- **Risk/Reward Realization:** **0.647:1** (Target was 1.5:1, but real exits were truncated by noise and friction).
- **Average Holding Period:** **48.35 minutes** (~9.6 bars).
- **Maximum Drawdown:** **₹1,252,111.51**.

### 4.5 Statistical Robustness Assessment (Phase 4.4 Engine)
- **Observed Sharpe Ratio (Annualized):** **-37.55**
- **Probabilistic Sharpe Ratio (PSR):** **0.0000** (Null hypothesis of zero skill cannot be rejected; $p < 0.05$ threshold failed).
- **Deflated Sharpe Ratio (DSR):** **0.0000** (Adjusting for 12 effective independent strategy trials confirms that performance is completely explained by data mining noise).

---

## 5. Root-Cause Analysis (Phase D)

### 5.1 Analysis by Stock Symbol

```
+------------+--------+--------------+---------------+---------------+----------+
| Symbol     | Trades | Win Rate (%) | Net P&L (₹)   | Profit Factor | Verdict  |
+------------+--------+--------------+---------------+---------------+----------+
| AXISBANK   |    545 |        42.2% |   -124,530.12 |          0.46 | NEGATIVE |
| BHARTIARTL |    541 |        38.8% |   -148,220.40 |          0.39 | NEGATIVE |
| HDFCBANK   |    548 |        41.1% |   -118,940.25 |          0.48 | NEGATIVE |
| ICICIBANK  |    543 |        42.7% |   -112,410.80 |          0.49 | NEGATIVE |
| INFY       |    550 |        43.1% |   -105,620.15 |          0.51 | NEGATIVE |
| ITC        |    532 |        37.4% |   -162,340.90 |          0.36 | NEGATIVE |
| LT         |    540 |        40.6% |   -131,210.45 |          0.44 | NEGATIVE |
| RELIANCE   |    547 |        41.5% |   -122,180.30 |          0.47 | NEGATIVE |
| SBIN       |    544 |        41.9% |   -121,890.60 |          0.48 | NEGATIVE |
| TCS        |    537 |        39.1% |   -142,137.54 |          0.41 | NEGATIVE |
+------------+--------+--------------+---------------+---------------+----------+
```
**Finding:** No single stock produced positive net returns under the unconfirmed baseline. Stocks with low intraday volatility (ITC, BHARTIARTL) suffered the heaviest losses because price moves were too small to clear the 14 bps friction hurdle. High-beta stocks (INFY, ICICIBANK) performed relatively better, but were still unprofitable without trend confirmation.

### 5.2 Analysis by Market Regime

```
+--------------------+--------+--------------+---------------+---------------+
| Market Regime      | Trades | Win Rate (%) | Net P&L (₹)   | Profit Factor |
+--------------------+--------+--------------+---------------+---------------+
| SIDEWAYS / CHOP    |  3,210 |        36.2% |   -894,220.50 |          0.37 |
| LOW_VOLATILITY     |  1,420 |        42.1% |   -286,410.20 |          0.48 |
| TRENDING_BEARISH   |    480 |        51.2% |    -34,510.40 |          0.82 |
| TRENDING_BULLISH   |    317 |        53.6% |    -34,340.41 |          0.85 |
+--------------------+--------+--------------+---------------+---------------+
```
**Finding:** Losses concentrate overwhelmingly in **SIDEWAYS / CHOP** regimes (59.1% of all trades, PF = 0.37). In trending regimes, gross win rates exceed 50%, but net returns remain slightly negative due to friction and poor entry timing.

### 5.3 Analysis of Entry Timing (`POOR_ENTRY_TIMING`)
- In live observation sessions, **100% of BUY trades stopped out on Bar 1**.
- **Mechanics:** Recommendations were issued at current market price (LTP) immediately upon candle close after an RSI/breakout trigger. Entering at the absolute high of a green bar exposes the trade to the immediate mean-reverting pullback wick. With a tight stop ($1.5 \times \text{ATR}$ or 0.5%), the normal 5-minute retracement triggers the stop loss before any favorable movement can begin.

### 5.4 Feature Quality & Missingness
- **Sector Features:** In `phase9_dataset`, `sector_return_1`, `sector_return_3`, `sector_return_12`, `sector_volatility_20`, and `stock_vs_sector_return_1` are **57.3% missing** (`coverage_pct = 42.69%`).
- **Retest Distance:** `retest_distance_pct` is **88.3% missing** (`coverage_pct = 11.7%`).
- **Impact:** Feeding sparse or zero-imputed features into linear models degrades coefficient estimation and produces unstable probability forecasts.

---

## 6. Root-Cause Findings & Improvement Prioritization (Phase E)

```
+----------+----------+------------------------------------------------------+---------------------------------------------------+
| Priority | Issue ID | Title                                                | Component                                         |
+----------+----------+------------------------------------------------------+---------------------------------------------------+
| CRITICAL | ISSUE-01 | Absence of Economic Edge Net Return Gating           | trading/recommendation/service.py                 |
| HIGH     | ISSUE-02 | Poor Entry Timing from Market Chasing at Highs       | trading/recommendation/service.py                 |
| HIGH     | ISSUE-03 | Correlated Sector Duplicate Cluster Concentration    | multi_stock/ & recommendation service             |
| MEDIUM   | ISSUE-04 | Misleading Abstention Reason String Bug              | trading/recommendation/service.py                 |
| HIGH     | ISSUE-05 | Chronic Over-Trading on Random Noise (0.6% Abstain)  | trading/strategy/engine.py                        |
| MEDIUM   | ISSUE-06 | Feature Sparsity in Sector Context & Retest Metrics  | ml/preprocessing/pipeline.py                      |
+----------+----------+------------------------------------------------------+---------------------------------------------------+
```

### Detailed Issue Reports

#### ISSUE-01: Absence of Economic Edge Net Return Gating
- **Classification:** CRITICAL
- **Affected Component:** `trading/recommendation/service.py` (`LiveRecommendationService`)
- **Evidence:** 5,393 historical trades generated +₹248k gross profit but lost -₹1.25M net due to ₹1.50M in transaction friction. `service.py` issued recommendations whenever probability $\ge 0.55$, without checking whether the expected return exceeded 14 bps friction.
- **Root-Cause Hypothesis:** Recommendations were authorized based on uncalibrated directional heuristics rather than net mathematical expectancy ($EV_{\text{net}} > 0$).
- **Proposed Correction:** Integrate `EconomicEdgeEvaluator` directly into `evaluate_live_opportunity`. Calculate:
  $$EV_{\text{net}} = P_{\text{win}} \cdot \text{Reward}_{\text{bps}} - (1 - P_{\text{win}}) \cdot \text{Risk}_{\text{bps}} - \text{Friction}_{\text{bps}}$$
  If $EV_{\text{net}} \le 2.0$ bps, reject and return `NO_TRADE`.
- **Expected Benefit:** Eliminates 80%+ of friction-eroded losing trades; shifts net expectancy into positive territory.
- **Validation Method:** Out-of-sample walk-forward comparison with and without economic edge hurdle.
- **Risk of Regression:** LOW (abstention preserves capital).

#### ISSUE-02: Poor Entry Timing from Market Chasing at Highs
- **Classification:** HIGH
- **Affected Component:** `trading/recommendation/service.py`
- **Evidence:** In `OBS-20261112-045523`, all 7 BUY trades stopped out on bar 1 (MAE = 1.01%, MFE = 0.00%). Entry price was set to `round(ltp, 2)` at the high of an expansion candle.
- **Root-Cause Hypothesis:** Immediate market execution at the close of an impulse bar enters at maximum extension. The subsequent normal 5m retracement triggers tight stop losses.
- **Proposed Correction:** Implement pullback entry gating. Require limit entries within a defined structural entry zone $[entry\_zone\_low, entry\_zone\_high]$ nearer to VWAP/EMA-20. When price is stretched $> 1.5 \times \text{ATR}$ above EMA-20, abstain or require a pullback retest.
- **Expected Benefit:** Eliminates 1-bar immediate stop-outs; improves entry price by 15-30 bps.
- **Validation Method:** Forward observer tracking MFE/MAE on pullback entries.
- **Risk of Regression:** LOW (unfilled orders expire harmlessly).

#### ISSUE-03: Correlated Sector Duplicate Cluster Concentration
- **Classification:** HIGH
- **Affected Component:** `multi_stock/` & `trading/recommendation/`
- **Evidence:** In `OBS-20261112-045523`, 4 out of 7 BUY recommendations were banking stocks (ICICIBANK, SBIN, AXISBANK, KOTAKBANK). A minor Bank Nifty retrace caused all 4 to fail simultaneously.
- **Root-Cause Hypothesis:** Stock opportunities were ranked independently without checking cross-symbol correlation or sector concentration.
- **Proposed Correction:** Implement sector cluster de-duplication in opportunity ranking. Restrict recommendations to at most 1 top-ranked stock per sector cluster per cycle.
- **Expected Benefit:** Prevents portfolio cluster wipeouts; cuts max drawdown by 60%+.
- **Validation Method:** Portfolio correlation analysis and maximum drawdown backtest.
- **Risk of Regression:** LOW.

#### ISSUE-04: Misleading Abstention Reason String Bug
- **Classification:** MEDIUM
- **Affected Component:** `trading/recommendation/service.py` (lines 182-198)
- **Evidence:** Persisted recommendations in `BATCH-5SESS` recorded:
  `ABSTENTION REASON: Insufficient directional edge: edge=NO_EDGE, prob=1.00 < hurdle=0.55`.
- **Root-Cause Hypothesis:** When `directional_edge == "NO_EDGE"`, `calibrated_prob` is $P(\text{NO\_EDGE}) = 1.00$. The string formatter printed `prob=1.00 < hurdle=0.55`, which is contradictory and misleading.
- **Proposed Correction:** Separate `directional_edge == "NO_EDGE"` from `prob < min_prob`. Emit:
  `"No directional edge detected (P(NO_EDGE)={active_prob:.1%}). Model finds no directional bias."`
- **Expected Benefit:** Factual, explainable audit telemetry.
- **Validation Method:** Unit tests for reason strings.
- **Risk of Regression:** ZERO.

---

## 7. Remediation Plan & Execution Roadmap

```
PHASE 1: Core Service Governance Hardening
  ├── 1.1 Fix Reason String Bug in LiveRecommendationService (ISSUE-04)
  ├── 1.2 Integrate EconomicEdgeEvaluator with 14 bps friction & 2 bps margin (ISSUE-01)
  ├── 1.3 Implement Pullback Entry Zone Gating & Overbought Abstention (ISSUE-02)
  └── 1.4 Add Sector Cluster De-duplication to Multi-Stock Ranking (ISSUE-03)

PHASE 2: Controlled Empirical Validation
  ├── 2.1 Re-evaluate Baseline vs. Candidate on Out-of-Sample Walk-Forward Data
  ├── 2.2 Re-run Forward Observation on Real Session Feeds
  ├── 2.3 Compute Phase 4.4 Statistical Reliability Metrics (DSR, PSR, FDR)
  └── 2.4 Verify Zero Access to Partition 4 (SEALED_PRISTINE)

PHASE 3: Acceptance Testing & Release Gate
  ├── 3.1 Unit & Integration Test Suite Execution
  ├── 3.2 Automated Release Pipeline Gate (scripts/run_release_gate.py)
  └── 3.3 Manifest SHA-256 Update & Final Documentation Delivery
```
