# STOCK_BOT — Advanced Intraday Indicator Dashboard
## Phase 1 Repository and Data-Contract Audit Report

**Audit Date:** 2026-10-12  
**Auditor:** Senior Quantitative & Full-Stack Systems Engineer  
**Workspace:** `/home/vishal-rajbans/STOCK_MODEL/Stock_Bot`  

---

### 1. Repository Integrity Baseline

- **Current Working Directory:** `/home/vishal-rajbans/STOCK_MODEL/Stock_Bot`
- **Active Branch:** `fix/v1-market-data-freshness-and-dashboard-chart`
- **HEAD Commit:** `6349127856add4c8cdd070122f874fe72a5bc8bf` (*Add comprehensive end-to-end integration tests for Module M1 and unit tests for Module M2*)
- **Upstream Tracking:** `origin/fix/v1-market-data-freshness-and-dashboard-chart` (aligned with remote)
- **Working-Tree Status (`git status --short`):**
  - Uncommitted modifications:
    - `M memory/long_term_memory.json`
    - `M nse_universe/v1_gates.py`
    - `M scripts/publish_live_review_snapshot.py`
    - `M tests/research/test_equity_news_provider.py`
    - `trading/live/canonical_live_orchestrator.py`
    - `trading/live/manual_decision.py`
    - `trading/paper/canonical_live_orchestrator.py`
    - `trading/risk/__init__.py`
    - `trading/risk/contracts.py`
  - Untracked files:
    - `tests/trading/test_m3_news_risk_gate.py`
    - `trading/risk/news_risk_contracts.py`
    - `trading/risk/news_risk_gate.py`
    - `trading/risk/news_risk_policy.py`
    - `trading/risk/news_risk_store.py`
  - **Invariant Rule A:** All existing user modifications and untracked files are preserved intact; none have been stashed, reset, or overwritten.
- **Python Environment:** Python 3.14.4 virtual environment located at `./.venv/bin/python`, pytest 9.1.1 at `./.venv/bin/pytest`.
- **Dashboard Execution:** Serviced via `dashboard/server.py` (serving `dashboard/index.html` on loopback host, read-only snapshot retrieval `/api/snapshot`, journal-backed manual review `/api/review`, and outcome recording `/api/outcome`).

---

### 2. Canonical Pipeline Data-Flow Trace

The data flow through the existing codebase was verified through source inspection:

```
Upstox V3 Market Feed (or Historical Session Data)
   ↓
Candle Aggregator & Validation (market/candles/aggregator.py, market/data/validation.py)
   ↓
Candle Schema Contract: timestamp (ISO IST), open, high, low, close, volume (market/candles/models.py)
   ↓
Indicator Engine (market/indicators/engine.py: trend.py, momentum.py, volatility.py, volume.py, structure.py)
   ↓
Feature Engineering (market/features/builder.py: 40-feature schema)
   ↓
Prediction Bot (ml/prediction/artifacts.py: champion model "phase9-logistic-v1")
   ↓
Strategy Engine & V1 Signal Contract (v1_signal/contracts.py: V1SignalContract)
   ↓
Risk Engine & 11 Hard Gates (nse_universe/v1_gates.py, trading/risk/)
   ↓
Execution Authority Gate (authority="MANUAL_REAL_MONEY_REVIEW", broker_execution=False)
   ↓
Snapshot Publisher (scripts/publish_live_review_snapshot.py -> operator_snapshot.json)
   ↓
Dashboard Server (dashboard/server.py: BaseHTTPRequestHandler loopback-only)
   ↓
Dashboard UI (dashboard/index.html: dynamic SVG chart + human review UI)
```

---

### 3. Current Chart & UI Audit

1. **Rendering Architecture:**
   - Visual rendering uses native SVG constructed dynamically in JavaScript (`renderChart()` in `dashboard/index.html`).
   - SVG viewBox: `0 0 900 275` (price chart).
   - Dynamic scaling maps `[min(low), max(high)]` (including entry/SL/target levels) to pixel coordinates.
2. **Current Overlays:**
   - Candlesticks: Solid rectangles with line wicks (Green `#00f59b` for bullish, Red `#ff3358` for bearish).
   - Forming candles: Rendered with dashed stroke (`stroke-dasharray="3,3"` and reduced opacity `0.35`).
   - Trade Geometry: Dashed horizontal lines for Entry (`#38bdf8`), Stop Loss (`#ff3358`), and Target (`#00f59b`).
   - Watermark Overlay: Data freshness and market state badge (e.g. `MARKET CLOSED`, `DELAYED`, `STALE`).
3. **Identified UI Gaps for Intraday Analysis:**
   - Overlays for EMA 9, EMA 20, EMA 50, Session VWAP, Bollinger Bands (Upper, Middle, Lower) are currently missing from the chart SVG.
   - Separate synchronized panels for Volume bars, RSI (14), MACD (12/26/9), ATR (14), and ADX (14) are not present.
   - The snapshot currently supplies candles for selected symbols, but does not yet deliver precomputed indicator series or confirmation profiles.

---

### 4. Technical Indicator Inventory

| Indicator | Implementation File | Formula & Parameters | In Model? | Status |
|---|---|---|---|---|
| **EMA 9/20/50** | `market/indicators/trend.py` | `close.ewm(span=N, adjust=False, min_periods=N).mean()` | Distances (%) in model; Absolute levels display-only | **Implemented** |
| **Session VWAP** | `market/indicators/trend.py` | `cumsum(typical_price * volume) / cumsum(volume)` resetting daily | Distance (%) in model; Absolute VWAP display-only | **Implemented** |
| **Bollinger Bands** | `market/indicators/volatility.py` | SMA(20) ± 2.0 × StdDev(20) | `bb_width_normalized` in model; Bands display-only | **Implemented** |
| **Volume** | `market/indicators/volume.py` | Raw volume, `rvol_20`, `volume_change_1` | `rvol_20`, `volume_change_1` in model; Bars display-only | **Implemented** |
| **RSI 14** | `market/indicators/momentum.py` | Wilder smoothing with `alpha = 1/14` | Directly in model (`rsi_14`) | **Implemented** |
| **MACD 12/26/9** | `market/indicators/momentum.py` | EMA(12) - EMA(26); Signal=EMA(9); Hist=MACD - Signal | `macd_histogram` in model; Lines display-only | **Implemented** |
| **ATR 14** | `market/indicators/volatility.py` | Wilder smoothing of True Range, `alpha = 1/14` | `atr_normalized` in model; Price ATR display-only | **Implemented** |
| **ADX 14 (+DI/-DI)** | *Missing in `market/indicators/`* | Wilder smoothing of +DM, -DM, TR, DX | Neither in model nor backend | **MISSING** (Needs canonical calculation) |

---

### 5. Safety Baseline & Execution Controls

- **Live Execution Lock:**
  - `v1_signal/contracts.py`: `broker_execution` defaults to `False`. The post-init hook explicitly enforces:
    ```python
    if self.broker_execution:
        raise ValueError("V1 contract must never authorize broker execution")
    if self.authority != "MANUAL_REAL_MONEY_REVIEW":
        raise ValueError("V1 signal authority must remain MANUAL_REAL_MONEY_REVIEW")
    ```
  - All automated order routing is locked. Zero broker orders can be placed.
- **Frozen Risk Limits:**
  - Capital per trade <= ₹1,000 max cost limit.
  - Risk per trade <= 0.5% - 1.0% portfolio equity.
  - Risk/Reward ratio strictly >= 1.5R.
  - 11 hard gates must evaluate to `approved == True` before a signal can be marked as `VALID_SETUP`.
- **Model Promotion Gates:**
  - Managed by `ChampionStateStore` (`.stock_bot_runtime/champion_state.jsonl`).
  - Active champion is verified as `phase9-logistic-v1`. No autonomous model promotion is permitted.

---

### 6. Phase 1 Verification and Exit Criteria

- [x] Repository and working-tree state documented.
- [x] Canonical data pipeline traced from feed to dashboard.
- [x] Current chart rendering and snapshot schema documented.
- [x] 8 target indicators audited and categorized.
- [x] Model feature schema (40 features) verified against `phase9-logistic-v1`.
- [x] Safety invariants and tests confirmed.
- [x] User modifications preserved.

