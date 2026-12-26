# STOCK_BOT — Prediction Model Improvement & Experiment Plan

**Document Version:** 1.0.0  
**Date:** 2026-11-15  
**Author:** Principal Quantitative ML Engineer & Financial ML Researcher  
**Repository:** `STOCK_MODEL/Stock_Bot`  
**Target Milestone:** Candidate Prediction Model Recovery (Phase 10 Experiments)  
**Safety Invariant:** `STOCK_BOT_LIVE_BROKER_ENABLED=false` | Authority: `OBSERVATION_ONLY`  
**Governing Rule:** Phase 9 artifacts (`phase9_logistic_v1.pkl`) remain strictly frozen and preserved. All experiments run in isolated versioned workspaces.

---

## 1. Executive Mandate & Guiding Principles

The root cause analysis confirmed that Phase 9's zero LONG recall was driven by a combination of unweighted linear model bias, feature drift, and an isotonic calibration ceiling defect that capped $P(\text{LONG})$ below the static 0.40 threshold. Crucially, economic simulations proved that simply forcing more trades via balanced argmax results in negative gross alpha ($-3.5\text{ bps}$) and massive net losses ($-750\%$ to $-860\%$) under 14.0 bps transaction friction.

Therefore, this experiment plan is governed by two fundamental principles:
1. **Trustworthy prediction is more important than prediction frequency.** The objective is **not** to force the model to generate more trades; it is to discover whether genuine, repeatable predictive information exists in the data that survives realistic transaction costs.
2. **Methodological Isolation & Zero Leakage.** All new models, calibrators, and feature sets will be versioned separately under `data/models/candidate_experiments/` without modifying frozen Phase 9 production files.

---

## 2. Experimental Tracks

```
+----------------------------------------------------------------------------------------------------+
|                                    PREDICTION EXPERIMENT TRACKS                                    |
+----------------------------------------------------------------------------------------------------+
| Track A: Calibration & Threshold Repair                                                            |
|          -> Replace one-vs-rest isotonic step function with joint Temperature Scaling / Softmax     |
|          -> Implement utility-calibrated, class-specific decision thresholds                      |
+----------------------------------------------------------------------------------------------------+
| Track B: Model Architecture & Non-Linear Interactions                                              |
|          -> Benchmark HistGradientBoosting & Regularized Random Forest with class_weight='balanced'|
|          -> Test L2/Elastic-Net Logistic Regression with feature interaction terms                 |
+----------------------------------------------------------------------------------------------------+
| Track C: Feature Engineering & Regime Conditioning                                                 |
|          -> Replace raw static distance percentages with rolling volatility-normalized z-scores    |
|          -> Condition directional scoring on certified Market Regime (Trend vs. Range)             |
+----------------------------------------------------------------------------------------------------+
| Track D: Multi-Timeframe (MTF) Data Integration                                                    |
|          -> Incorporate genuine higher-timeframe (15m/1h) trend alignment to filter 5m noise        |
+----------------------------------------------------------------------------------------------------+
```

---

### Track A: Calibration & Decision Threshold Repair

#### Defect Addressed:
The one-vs-rest isotonic calibrator operates independently on each class. When raw linear probabilities for a minority class are poorly ranked on the validation set, the upper step threshold locks below the static decision threshold ($0.27215 < 0.40$).

#### Experimental Interventions:
1. **Multiclass Temperature Scaling (Platt Softmax):**
   Fit a single scalar temperature $T > 0$ on the validation partition to calibrate the multiclass logit vector $\mathbf{z}$:
   $$p_i = \frac{e^{z_i / T}}{\sum_{j=1}^K e^{z_j / T}}$$
   *Advantage:* Preserves the rank order of raw predictions and guarantees that probabilities sum to 1.0 without distorting class argmax or creating artificial probability ceilings.
2. **Adaptive Decision Thresholding (Utility Optimization):**
   Replace static $p \ge 0.40$ with decision-theoretic utility thresholding fitted strictly on the validation set:
   $$t_k^* = \arg\max_{t} \mathbb{E}[\text{Net P\&L} \mid P(Y = k) \ge t] - \text{Transaction Friction}$$
   *Constraint:* Thresholds must be validated for stability across symbols and sessions, and must never be tuned on the holdout test set.

---

### Track B: Non-Linear Model Architecture

#### Defect Addressed:
Linear logistic regression cannot model non-linear interactions between momentum and volatility (e.g., an RSI of 55 in a low-volatility trend vs. a high-volatility range).

#### Candidate Models:
1. **`HistGradientBoostingClassifier` (Experiment B1):**
   - Parameters: `max_iter=150`, `max_depth=4`, `learning_rate=0.05`, `class_weight='balanced'`, `min_samples_leaf=30`, `l2_regularization=1.0`.
   - Native handling of missing values (eliminating imputation artifacts).
   - Early stopping on validation loss (patience = 10 rounds).
2. **Balanced Regularized Random Forest (Experiment B2):**
   - Parameters: `n_estimators=150`, `max_depth=6`, `class_weight='balanced_subsample'`, `min_samples_leaf=25`.
   - Reduces variance and prevents leaf overfitting on noisy 5-minute bars.
3. **Calibrated Balanced Logistic Baseline (Experiment B3):**
   - Logistic regression with `class_weight='balanced'`, elastic-net penalty ($L_1 / L_2$ mix), coupled with Temperature Scaling.

---

### Track C: Feature Engineering & Regime Conditioning

#### Defect Addressed:
Features such as `previous_day_high_distance_pct` and `opening_range_low_distance_pct` drifted significantly across sessions, breaking static distance assumptions.

#### Feature Enhancements:
1. **Volatility-Normalized Z-Score Features:**
   Replace raw percentage distances with rolling ATR/realized volatility standard units:
   $$z_{\text{dist}} = \frac{P_t - \text{Level}_t}{\text{ATR}_{14, t}}$$
   *Advantage:* Normalizes feature scale across both high-volatility and low-volatility regimes.
2. **Explicit Market Regime Conditioning:**
   Use the existing [`detect_market_regime()`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/market/regime/detector.py) engine to partition or modulate model scoring:
   - In `TREND_UP`: Suppress SHORT candidates; lower LONG confirmation threshold.
   - In `TREND_DOWN`: Suppress LONG candidates; lower SHORT confirmation threshold.
   - In `RANGE`: Require mean-reversion exhaustion signals (RSI extremes + Bollinger Band touch).
   - In `HIGH_VOLATILITY`: Abstain from all directional trades (`NO_EDGE`).

---

### Track D: Multi-Timeframe Confirmation (Prerequisite: Genuine Data)

#### Defect Addressed:
5-minute intra-bar noise generates negative gross edge ($-3.5\text{ bps}$) when evaluated in isolation.

#### Architecture:
1. When genuine 15m and 1h historical candle archives are ingested, construct higher-timeframe trend alignment:
   - 1-hour trend direction: `ema_20 > ema_50` and `close > vwap`.
   - 15-minute pullback condition: Price tests 15m EMA 20 without breaking structure.
   - 5-minute micro-trigger: Directional breakout or candle engulfing.
2. Directional trade candidate generation is permitted **only** when 1h, 15m, and 5m alignments agree.

---

## 3. Strict Validation & Anti-Leakage Protocol

```
+----------------------------------------------------------------------------------------------------+
|                                    CHRONOLOGICAL PARTITIONS                                        |
+---------------------------------------+-----------------------------+------------------------------+
| Training Partition (70%)              | Validation Partition (15%)  | Final Holdout Test (15%)     |
| [2026-06-29 -> 2026-08-26 05:15 UTC]  | [2026-08-26 07:15 -> 09-11] | [2026-09-11 05:55 -> 09-15]  |
|                                       |                             |                              |
| * Feature scaling fit                 | * Hyperparameter selection  | * Gated final certification  |
| * Base model training                 | * Probability calibration   | * ZERO hyperparameter tuning |
|                                       | * Threshold optimization    | * Evaluated ONCE at the end  |
+---------------------------------------+-----------------------------+------------------------------+
| <---------- 60-min Purge -----------> | <------ 60-min Purge -----> |                              |
+---------------------------------------+-----------------------------+------------------------------+
```

### Protocol Requirements:
1. **Purging & Embargo:** 60-minute purge window strictly enforced between all partitions (exceeding maximum 45-minute label horizon).
2. **Calibration Isolation:** Probability calibrators and temperature scalers must be fitted **exclusively on validation data**.
3. **Holdout Inviolability:** The final holdout test partition (817 samples) must remain completely untouched until candidate models satisfy all validation gates. Any candidate tuned against the final test set is disqualified.
4. **Leakage Audit:** All feature transformations must use rolling causal statistics only.

---

## 4. Evaluation Matrix & Promotion Gating Criteria

Every candidate model must clear two independent gate tiers before being considered for promotion:

### Tier 1: Statistical Prediction Gates (Evaluated on Validation Partition)
| Metric | Minimum Required Gate | Baseline Reference (Phase 9) |
| :--- | :---: | :---: |
| **Balanced Accuracy** | $\ge \mathbf{42.0\%}$ | 36.38% |
| **Macro F1 Score** | $\ge \mathbf{0.3800}$ | 0.2948 |
| **LONG_SUCCESS Recall** | $\ge \mathbf{20.0\%}$ | **0.00% (CRITICAL FAILURE)** |
| **SHORT_SUCCESS Recall**| $\ge \mathbf{20.0\%}$ | 18.32% |
| **Multiclass Brier Score**| $\le \mathbf{0.6300}$ | 0.6380 (vs. Class Prior 0.6375) |
| **Expected Calibration Error (ECE)** | $\le \mathbf{0.0500}$ | 0.0453 |
| **Abstention Rate (NO_EDGE)** | $\mathbf{35\% \le \text{Rate} \le 75\%}$ | 88.62% |

### Tier 2: Economic Backtest Gates (Evaluated under 14.0 bps Friction)
| Economic Metric | Minimum Required Gate | Baseline Reference (Phase 9) |
| :--- | :---: | :---: |
| **Gross Alpha / Edge** | $> \mathbf{+5.0\text{ bps}}$ per trade | $-0.18\text{ bps}$ (Filtered) / $-3.58\text{ bps}$ (Raw) |
| **Net Expectancy** | $> \mathbf{0.0\text{ bps}}$ (Net Profitable) | **$-14.18\text{ bps}$** |
| **Profit Factor** | $\ge \mathbf{1.15}$ | 0.94 |
| **Maximum Equity Drawdown** | $\le \mathbf{25.0\%}$ | 75.31% (Compounded) / 100% (Ruin) |
| **Trade Opportunity Volume** | $\ge \mathbf{250\text{ trades}}$ | 977 trades |

*Rule:* A model that passes Tier 1 statistical gates but fails Tier 2 economic gates is **strictly rejected**. Prediction accuracy without economic surplus is non-deployable.

---

## 5. Implementation Roadmap & Milestones

| Milestone ID | Task Description | Deliverables | Target Timeline |
| :--- | :--- | :--- | :---: |
| **EXP-01** | Temperature Scaling & Platt Softmax Implementation | `ml/models/temperature_scaling.py`, test suite | Day 1 |
| **EXP-02** | HistGradientBoosting Experiment Pipeline | `data/models/candidate_experiments/hgb_v1.pkl` | Day 1–2 |
| **EXP-03** | Volatility-Normalized Z-Score Features | `market/features/normalized_builder.py` | Day 2 |
| **EXP-04** | Market Regime-Conditioned Decision Thresholding | `trading/strategy/regime_gated_predictor.py` | Day 2–3 |
| **EXP-05** | Validation Gate Evaluation & Candidate Pruning | `docs/experiments/CANDIDATE_GATE_REPORT.json` | Day 3 |
| **EXP-06** | Final Untouched Holdout Test & Economic Certification | `docs/experiments/FINAL_OOS_CERTIFICATION.md` | Day 4 |

---

## 6. Versioning & Governance Constraints

1. **Artifact Location:** All experimental artifacts must be saved under:
   - Models: `data/models/candidate_experiments/{experiment_id}.pkl`
   - Manifests: `data/models/candidate_experiments/{experiment_id}_manifest.json`
   - Reports: `docs/experiments/{experiment_id}_report.json`
2. **Preservation of Phase 9:** Under no circumstances shall `data/models/phase9/phase9_logistic_v1.pkl` be overwritten or deleted.
3. **Safety Locks:** All experiment scripts must enforce `STOCK_BOT_LIVE_BROKER_ENABLED=false` and authority `OBSERVATION_ONLY`.
