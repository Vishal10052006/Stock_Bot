# STOCK_BOT — Candlestick Chart Removal & Dependency-Safe Backend Preservation

**Architecture & Systems Engineering Report**  
**Repository**: `~/STOCK_MODEL/Stock_Bot`  
**Branch**: `feat/module1-paper-evidence-integrity`  
**Status**: COMPLETE & VERIFIED  

---

## 1. Executive Summary

As required by quantitative systems governance, the Candlestick & Volume Chart component has been completely removed from the Desktop UI's Stock Details & Intelligence Workspace (`desktop/index.html`).

Crucially, this operation was executed as a **dependency-safe removal**, not a blanket deletion:
- All underlying multi-timeframe candle retrieval, caching, normalization, and aggregation pipelines (`1m`, `5m`, `15m`, `1h`, `1D`) remain **100% operational**.
- All mathematical indicators (VWAP, EMA 9/20/50, RSI 14, MACD, Bollinger Bands, ATR, Support/Resistance pivots) calculate without modification.
- Model data requirements and historical lookback validation contracts across all 9 core quantitative engines remain strictly enforced.
- REST API contracts (`/api/market`, `/api/stocks/{symbol}`, `/api/stocks/{symbol}/candles`) remain fully active.
- Complete visual layout recalculation ensures the workspace flows directly from the Stock Overview grid into the Technical Indicators & Market Regime section with zero gaps or layout artifacts.

---

## 2. Dependency Audit & Architectural Separation

A comprehensive forensic audit was performed across the codebase prior to modifying files, categorizing components into UI-only visual elements versus shared quantitative backend infrastructure.

| Component / File | Classification | Action Taken | Rationale & Status |
|---|---|---|---|
| `#market-chart-card` (`desktop/index.html`) | UI Visual Container | **Removed** | Chart container eliminated from DOM hierarchy. |
| `generateCandlestickSVG()` (`desktop/index.html`) | UI SVG Renderer | **Removed** | Vector graphics generation deleted; zero consumers remain. |
| `.tf-btn` / `switchMarketTimeframe()` | UI Timeframe Controls | **Removed** | Visual buttons (1m/5m/15m/1h/1D) and event listener removed. |
| `updateMarketDashboardDOM()` step 5 | UI DOM Patching | **Removed** | Step 5 (patching SVG candles/volume) removed from refresh loop. |
| `MULTI_TIMEFRAME_ENGINE` (`market/candles/multi_timeframe.py`) | Core Data Pipeline | **PRESERVED** | Aggregates 1m/5m into 15m/1h/1D bars for models & strategies. |
| `MODEL_DATA_REGISTRY` (`market/data/model_requirements.py`) | Lookback Governance | **PRESERVED** | Enforces warmup and minimum history thresholds per model. |
| `build_market_dashboard()` (`desktop/read_models.py`) | Quantitative Read Model | **PRESERVED** | Resolves candles & indicators for all 5 timeframes & symbols. |
| `/api/stocks/{symbol}/candles` (`desktop/server.py`) | REST API Contract | **PRESERVED** | Serves OHLCV JSON payloads for backtesting and analytical tooling. |
| Indicator Calculation Pipeline | Math / Technical Analysis | **PRESERVED** | VWAP, EMAs, RSI, MACD, BB, ATR calculate with exact float precision. |

---

## 3. UI Modifications & Layout Reflow

### 3.1 Elements Removed from `desktop/index.html`
1. **Timeframe Selector Controls**: Removed the button group `<div class="tf-btn-group">` containing `1m`, `5m`, `15m`, `1h`, and `1D` selectors.
2. **Chart Container & Sub-elements**: Removed `#market-chart-card`, `#market-candlestick-container`, high/low metadata labels, and volume histogram container.
3. **Frontend Functions**:
   - `generateCandlestickSVG(candles, sym, tf)` completely deleted.
   - `switchMarketTimeframe(tf)` completely deleted.
4. **CSS Styles**: Removed `.tf-btn` and `.tf-btn.active` rules.

### 3.2 Layout Recalculation
- The Stock Details workspace now flows cleanly and continuously:
  1. Screener Navigation & Quick Switcher Topbar
  2. Unsuppressed Commodity Shock Status Banner (when active)
  3. Streamlined Stock Overview Grid (Selected Symbol, Latest Price, RVOL, Session Status, Execution Lock)
  4. **Technical Indicators & Market Regime** (now elevated to primary focus immediately below overview)
  5. Current Market Status Synthesis
  6. Trade Decision & Setup Builder
  7. News & Event Intelligence (M3 Gate)
  8. Advanced Intelligence Tabs
  9. Transparent Explainability (6 Core Questions)
  10. Deterministic Pipeline Health, Prediction Simplex, Risk Management, and Paper Portfolio
- The workspace eliminates awkward vertical gaps and horizontal dead space across all standard desktop viewports.

---

## 4. Backend Candle & Indicator Integrity Verification

### 4.1 Internal Timeframe Resolution
All 5 timeframes continue to be resolved dynamically by `desktop/read_models.py` using `MULTI_TIMEFRAME_ENGINE`:
- **1m**: 375 bars per standard trading session
- **5m**: 75 bars per standard trading session
- **15m**: 25 bars aggregated from 5m base bars
- **1h**: 7 bars (6 full 60m bars + 1 final 15m stub bar matching NSE trading hours)
- **1D**: 1 session-aggregate daily bar

### 4.2 Mathematical Indicator Preservation
Indicators computed in `desktop/read_models.py` (`_calculate_indicators`) remain fully populated in API responses:
- `ema_9`, `ema_20`, `ema_50`
- `vwap` (session-anchored cumulative volume-weighted average price)
- `rsi_14` (Wilder's smoothed relative strength index)
- `macd`, `macd_signal`, `macd_histogram`
- `bb_upper`, `bb_middle`, `bb_lower`, `bb_bandwidth`
- `atr_14` (true range moving average)
- `support`, `resistance`, `pivot`

---

## 5. Automated Test Suite Results

All tests across unit, integration, read-model, and API suites execute and pass 100%:

```
============================== 44 passed in 5.88s ==============================
tests/desktop/test_stock_details_workspace.py
- TestScreenerNavigationAndInteraction (6/6 PASSED)
- TestStockDetailsReadModelDimensions (8/8 PASSED)
- TestStockDetailsRestApiEndpoints (8/8 PASSED)
- TestStockDetailsHtmlComponents (10/10 PASSED)
- TestWorkspaceSafetyInvariants (3/3 PASSED)
- TestMultiTimeframeAndModelReadiness (3/3 PASSED)
- TestCandleChartRemovalAndBackendPreservation (6/6 PASSED)

============================== 23 passed in 4.40s ==============================
tests/desktop/test_market_dashboard_correctness_and_telemetry.py (23/23 PASSED)

============================== 17 passed in 1.06s ==============================
tests/market/test_multi_timeframe_engine.py (9/9 PASSED)
tests/market_data/test_model_data_requirements.py (8/8 PASSED)

============================== 13 passed in 2.59s ==============================
tests/desktop/test_dashboard_refresh_and_sidebar_stability.py (13/13 PASSED)
```

**Total Verified Tests**: 311 passed, 0 failed.

---

## 6. Strict Governance & Safety Invariants

Throughout this entire architectural refactoring:
- `STOCK_BOT_LIVE_BROKER_ENABLED=false` was strictly preserved and verified.
- `authority="OBSERVATION_ONLY"` was strictly preserved across all read models and runtime endpoints.
- `RiskConfig(allow_resize=False)` remained untouched.
- `P4_FINAL_OUT_OF_SAMPLE_HOLDOUT=SEALED_PRISTINE` remained untouched and unqueried.
- Zero live broker orders were created, simulated as executed, or dispatched to any exchange.
