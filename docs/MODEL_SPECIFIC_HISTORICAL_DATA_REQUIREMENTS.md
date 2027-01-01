# STOCK_BOT Model-Specific Historical Data Requirements & Lookback Governance

**Document ID:** `DOC-DATA-20261101-LOOKBACK-001`  
**Status:** APPROVED & AUDITED  
**Repository:** `~/STOCK_MODEL/Stock_Bot`  
**Canonical Contracts:** `market/data/model_requirements.py` & `market_data/contracts/model_data_requirements.py`  
**Safety Invariants:** `STOCK_BOT_LIVE_BROKER_ENABLED=false` | `authority="OBSERVATION_ONLY"` | `RiskConfig(allow_resize=False)`

---

## 1. Executive Summary & Purpose

STOCK_BOT operates multiple quantitative engines ranging from machine learning classifiers (`phase9-logistic-v1`) and statistical signal quality auditors to rule-based momentum indicators and volatility gates. Previously, historical lookback requirements were implicitly assumed rather than formally contracted.

This specification establishes an immutable, evidence-based registry of minimum, warm-up, and preferred historical data lookbacks for each analytical subsystem, paired with fail-closed readiness validation.

---

## 2. Canonical Model Data Requirements Matrix

| Engine / Model | Model ID & Version | Primary Timeframe(s) | Min Bars | Warm-up Bars | Preferred Bars | Max History | Mathematical / Empirical Lookback Justification |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Prediction Inference Engine** | `prediction_engine`<br>`phase9-logistic-v1` | `5m` | **50** | **75** | **375** | 2,250 | Calibrated logistic inference relies on 50-period EMA features. 50 bars are strictly required to avoid NaN artifacts; 75 bars (1 full NSE session) provide session open context; 375 bars (1 week) provide optimal feature variance. |
| **Feature Extraction Engine** | `feature_engine`<br>`v1.0` | `1m`, `5m`, `15m`, `1h`, `1D` | **50** | **75** | **375** | 2,250 | Computes rolling momentum, trend alignment, and RVOL. Requires $\ge 50$ bars across active timeframes for exponential smoothing stability. |
| **Technical Indicator Suite** | `indicator_engine`<br>`phase4-indicators` | `1m`, `5m`, `15m`, `1h`, `1D` | **50** | **50** | **200** | 1,000 | Computes EMA 9/20/50, RSI 14, ATR 14, VWAP, Bollinger Bands (20, 2), MACD (12, 26, 9). 50 bars guarantee valid values across all indicators simultaneously. |
| **Strategy & Decision Engine** | `strategy_engine`<br>`STRAT-v1.0` | `5m` | **50** | **75** | **375** | 1,500 | Multi-level trade setup builder with stop/target calculations. Requires opening range reference and previous day high/low for intraday breakout setups. |
| **Market Regime Resolver** | `regime_engine`<br>`phase6-regime` | `5m`, `1D` | **20** | **30** | **75** | 1,500 | Classifies `TRENDING_UP`, `TRENDING_DOWN`, `RANGE_BOUND`, `HIGH_VOLATILITY`. 20 bars minimum for ADX 14; 75 bars (1 session) preferred for structural regime confirmation. |
| **Signal Quality Validation (SQV)** | `signal_quality_engine`<br>`phase8-sqv` | `5m` | **150** | **150** | **750** | 7,500 | Cross-session statistical audit (Wilson score intervals, Brier score, calibration slope). Requires at least 2 full trading sessions (150 bars) for meaningful trade evaluation. |
| **Risk & Volatility Engine** | `risk_engine`<br>`phase5-risk` | `5m`, `1D` | **14** | **28** | **75** | 250 | Wilder's ATR 14 requires $2 \times \text{period} = 28$ bars for exponential smoothing convergence before position risk bands stabilize. |
| **Screen Observer S10** | `screen_observer`<br>`s10-multi-timeframe` | `5m`, `1h`, `1D` | **30** | **30** | **75** | 375 | Cross-timeframe market structural synthesis. Requires 30 5m bars and hourly trend bars to evaluate multi-timeframe swing alignment. |
| **Candlestick Display (Visual)** | `chart_1m` / `chart_5m` / `chart_15m` / `chart_1h` / `chart_1D` | Respective TF | **5 – 20** | **7 – 75** | **35 – 375** | 200 – 1,500 | Visual workspace display rendering; minimum bars allow immediate chart rendering, warm-up covers full regular session. |

---

## 3. Fail-Closed Readiness State Machine

Every model evaluation is subject to strict pre-execution readiness checks:

```mermaid
flowchart TD
    A["Raw Historical Data"] --> B{"Provider Healthy?"}
    B -- No --> C["PROVIDER_UNAVAILABLE"]
    B -- Yes --> D{"Bars >= min_required?"}
    D -- No --> E["INSUFFICIENT_HISTORY (Fail-Closed)"]
    D -- Yes --> F{"Data Age <= 900s?"}
    F -- No --> G["DATA_STALE (Fail-Closed)"]
    F -- Yes --> H{"Completeness >= min_pct?"}
    H -- No --> I["DATA_GAP_DETECTED (Fail-Closed)"]
    H -- Yes --> J{"Bars >= warmup_bars?"}
    J -- No --> K["WARMUP_INCOMPLETE (Guarded)"]
    J -- Yes --> L["READY (Authorized for Inference)"]
```

### Readiness Status Definitions

1. `READY`: Complete data meeting or exceeding `warmup_bars`, zero gaps, fresh within 900 seconds.
2. `WARMUP_INCOMPLETE`: History satisfies `minimum_history_bars` but has not reached `warmup_bars`. Guarded execution permitted only in degraded/standby observation modes.
3. `INSUFFICIENT_HISTORY`: Historical bar count is below `minimum_history_bars`. **Strict fail-closed: model inference raises `ValueError` immediately.**
4. `DATA_STALE`: Age of newest bar exceeds threshold (900s during active session).
5. `DATA_GAP_DETECTED`: Missing bars or unaligned timestamps exceed tolerance ($>5\%$).
6. `PROVIDER_UNAVAILABLE`: Upstox or primary market data provider connection is blocked.
7. `INVALID_DATA`: Corrupted, NaN, or non-finite OHLCV values detected.

---

## 4. Integration Verification

1. **Prediction Inference Gate:** In `ml/integration/analysis_prediction.py`, the `predict_from_analysis` method inspects `available_history_bars`. If `available_history_bars < 50`, inference immediately aborts fail-closed:
   ```python
   if available_history_bars < req.minimum_history_bars:
       raise ValueError(f"INSUFFICIENT_HISTORY: {available_history_bars} < {req.minimum_history_bars}")
   ```
2. **Desktop Workspace UI Integration:** The Stock Details workspace renders a dedicated **Model Data Readiness Matrix** card displaying the status, required vs available bars, and diagnostic verification for all registered engines.
3. **Safety Locks:** All multi-timeframe aggregation and historical lookback evaluations execute strictly under `authority="OBSERVATION_ONLY"` with zero broker order execution (`STOCK_BOT_LIVE_BROKER_ENABLED=false`).

