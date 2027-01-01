# STOCK_BOT — PHASE 5.2.11 INFERENCE PIPELINE EQUIVALENCE

## 1. Scope & Objective

To verify whether the evaluated prospective predictions generated during Phase 5.2.5–5.2.10 reflect the identical inference pipeline as certified in Phase 5.2.1–5.2.4.

True equivalence requires proving not merely that model weights match, but that feature schema, column ordering, preprocessing scaling, probability calibration, decision thresholds, and output mappings are bit-for-bit identical.

---

## 2. Feature Schema & Column Ordering

All models (Candidates 1, 2, 3, and 5) evaluate an exact, ordered sequence of 24 quantitative features:

| Index | Feature Column Name | Mathematical Description | Lineage / Origin |
| :---: | :--- | :--- | :--- |
| 0 | `price_to_sma20` | $(Close / SMA_{20}) - 1$ | Trend Deviation |
| 1 | `price_to_sma50` | $(Close / SMA_{50}) - 1$ | Medium Trend Deviation |
| 2 | `sma20_sma50_ratio` | $(SMA_{20} / SMA_{50}) - 1$ | Moving Average Convergence |
| 3 | `ret_1d` | 1-day percentage close return | Momentum |
| 4 | `ret_3d` | 3-day percentage close return | Momentum |
| 5 | `ret_5d` | 5-day percentage close return | Momentum |
| 6 | `ret_10d` | 10-day percentage close return | Momentum |
| 7 | `ret_20d` | 20-day percentage close return | Momentum |
| 8 | `trend_persistence_10d` | Ratio of positive return days over 10 sessions | Trend Consistency |
| 9 | `rsi_14` | 14-period Relative Strength Index | Momentum / Mean Reversion |
| 10 | `rsi_7` | 7-period Relative Strength Index | Short-term Momentum |
| 11 | `z_score_20` | $(Close - \mu_{20}) / \sigma_{20}$ | Statistical Distance |
| 12 | `bb_pct_b` | Bollinger Band %B indicator | Volatility Envelope |
| 13 | `ret_3d_zscore` | Normalized 3-day return | Standardized Momentum |
| 14 | `rel_vol_20` | Volume relative to 20-day average volume | Liquidity Inflow |
| 15 | `vol_expansion` | Ratio of current volume to 5-day volume | Volume Burst |
| 16 | `vol_capitulation` | Heavy volume on large down session | Capitulation Indicator |
| 17 | `obv_slope_5d` | 5-day slope of On-Balance Volume | Cumulative Flow |
| 18 | `atr_14_pct` | Average True Range as % of price | Volatility Scale |
| 19 | `realized_vol_20d` | 20-day annualized realized volatility | Dispersion |
| 20 | `vol_ratio_20_50` | Ratio of short to medium realized volatility | Volatility Regime |
| 21 | `bb_bandwidth` | Bollinger Band width | Volatility Squeeze |
| 22 | `stock_rel_strength_20d`| Asset 20-day return minus NIFTY 50 20-day return | Cross-Sectional Alpha |
| 23 | `market_breadth_sma50` | Fraction of universe trading above 50 SMA | Macro Regime |

**Audit Verification**: The ordered list stored in `bundle['features']` across Candidates 1, 2, 3, and 5 is identical in all four bundles.

---

## 3. Preprocessing & Scaling Pipeline

1. **StandardScaler Parameters**:
   - Each model bundle encapsulates a pre-fitted `sklearn.preprocessing.StandardScaler` object.
   - Vectors `scaler.mean_` and `scaler.scale_` match the historical training-sample statistics up to the historical cutoff (`2026-10-15`).
   - No prospective data is incorporated into scaler mean or variance calculation (zero forward look-ahead leakage).
2. **Missing Feature Imputation**:
   - Fail-closed invariant: If any feature in `feat_cols` contains `NaN` or `None`, prediction generation is aborted for that symbol (`if row_feats.isna().any().any(): continue`).

---

## 4. Model Architectures & Parameter Invariants

### 4.1 Candidate 1: Ridge 5-Day Continuous Regressor
- **Architecture**: `sklearn.linear_model.Ridge(alpha=50.0)`.
- **Learned Intercept**: `+0.0036935172566465706`.
- **Top Positive Weights**: `market_breadth_sma50` (+0.00344), `rsi_14` (+0.00307), `ret_20d` (+0.00225).
- **Top Negative Weights**: `price_to_sma50` (-0.00288), `stock_rel_strength_20d` (-0.00289), `sma20_sma50_ratio` (-0.00227).
- **Inference Mapping**: `predicted_return = float(m.predict(X)[0])`. `predicted_direction = 1 if predicted_return > 0 else -1`.

### 4.2 Candidate 2: Logistic Regression 5-Day Directional Classifier
- **Architecture**: `sklearn.linear_model.LogisticRegression()`.
- **Learned Intercept**: `[0.13558487]`.
- **Decision Threshold**: Probability threshold $\tau = 0.50$.
- **Inference Mapping**:
  - `prob_up = float(m.predict_proba(X)[0, 1])`.
  - `predicted_direction = 1 if prob_up > 0.5 else 0`.
  - `predicted_return = float((prob_up - 0.5) * 0.04)`.
  - `prediction_confidence = prob_up`.

### 4.3 Candidate 3: HistGBM 5-Day Directional Classifier
- **Architecture**: `sklearn.ensemble.HistGradientBoostingClassifier()`.
- **Tree Depth / Estimators**: 100 boosting stages, max leaf nodes = 31.
- **Decision Threshold**: $\tau = 0.50$.
- **Inference Mapping**:
  - `prob_up = float(m.predict_proba(X)[0, 1])`.
  - `predicted_direction = 1 if prob_up > 0.5 else 0`.
  - `predicted_return = float((prob_up - 0.5) * 0.04)`.

### 4.4 Candidate 4: Family E Relative Strength Ranking
- **Architecture**: Rule-based cross-sectional rank engine.
- **Specification**: Top-ranked stock based on `stock_rel_strength_20d` evaluated daily.
- **Ranking Rule**: Strictly cross-sectional; asset with highest relative strength is designated long signal.

### 4.5 Candidate 5: Downside Risk Logistic Classifier
- **Architecture**: `sklearn.linear_model.LogisticRegression()`.
- **Target Event**: Holding-period maximum adverse excursion exceeding $-1.5\%$ ($\text{MAE} < -0.015$).
- **Learned Intercept**: `[0.33464573]`.
- **Top Positive Weights**: `atr_14_pct` (+0.5247), `price_to_sma50` (+0.7542), `stock_rel_strength_20d` (+0.1847).
- **Inference Mapping**:
  - `prob_down = float(m.predict_proba(X)[0, 1])`.
  - `predicted_downside_probability = prob_down`.
  - `predicted_direction = 0` (Defensive risk classification).

---

## 5. End-to-End Inference Reproducibility

Automated tests in `tests/ml/test_phase5_2_11_reconciliation.py` verify that passing the validated market features through these frozen pipelines reproduces the exact outputs stored in `data/evaluation/phase5_2_prediction_ledger.parquet`.

**Conclusion**: The inference pipeline in operational use is 100% equivalent to the frozen specification certified in Phase 5.2.1–5.2.4.
