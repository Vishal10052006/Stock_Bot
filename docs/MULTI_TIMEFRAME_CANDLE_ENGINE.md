# STOCK_BOT Multi-Timeframe Candle Engine Architecture & Verification Report

**Document ID:** `DOC-ENG-20261101-MTF-001`  
**Status:** IMPLEMENTED & AUDITED  
**Repository:** `~/STOCK_MODEL/Stock_Bot`  
**Branch:** `feat/module1-paper-evidence-integrity`  
**Safety Invariants:** `STOCK_BOT_LIVE_BROKER_ENABLED=false` | `authority="OBSERVATION_ONLY"` | `RiskConfig(allow_resize=False)`

---

## 1. Executive Summary & Root-Cause Matrix

Prior to this implementation, only the `5m` candlestick view was operational within the Stock Details Intelligence Workspace. Attempting to select `1m`, `15m`, `1h`, or `1D` resulted in unresponsive views, missing candle series, or server errors. A forensic architectural audit identified root causes across provider contracts, aggregation mathematics, session boundary alignment, and frontend synchronization.

### Root-Cause Analysis Matrix

| Timeframe | API Support | Backend Cache | Aggregation Logic | Frontend Interaction | Root Cause & Resolution |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **1m** | Supported via Upstox `/historical-candle/{instrument_key}/minute` | Absent; only 5m base cached | Aggregator lacked 1m ingestion pipeline | Client handler `switchMarketTimeframe` did not invoke REST endpoints | Implemented native 1m ingestion & endpoint `/api/stocks/{symbol}/candles?timeframe=1m` |
| **5m** | Supported & working baseline | 75 bars/session cached | Baseline operational | Functional | Preserved without regression; verified against reference telemetry |
| **15m** | Supported natively or via 3x 5m aggregation | Missing timeframe router | No auto-aggregation fallback | Timeframe button had no dynamic listener | Built `aggregate_candles(source, '15m', '5m')` aggregating exactly 3 5m bars per 15m bucket |
| **1h** | Supported via 60m buckets | Missing | Raised `ValueError` on 375-min session ($375 \pmod{60} = 15$) | Buttons unresponsive | Implemented NSE-aligned hourly aggregation: 6 60m bars (09:15–15:15) + 1 15m closing bar (15:15–15:30) |
| **1D** | Upstox uses `/days/1` rather than `/minutes/1440` | Missing | `HistoricalDataRequest` rejected requests $>300$ minutes | Inactive | Implemented full session daily aggregation (09:15–15:30 IST) producing canonical 1-day OHLCV bar |

---

## 2. Supported Timeframe Implementation

The engine defines canonical timeframe representations in `market/candles/multi_timeframe.py`:

```
1m  -> 1 minute   (375 bars per standard NSE equity session)
5m  -> 5 minutes  (75 bars per standard NSE equity session)
15m -> 15 minutes (25 bars per standard NSE equity session)
1h  -> 60 minutes (7 bars: 6 full 60m bars + 1 15m closing bar)
1D  -> 1 day      (1 bar per session: 09:15 to 15:30 IST)
```

### Strict Temporal Invariants
1. **Timezone Uniformity:** Strictly `Asia/Kolkata` (IST, UTC+05:30). Naive timestamps are rejected fail-closed.
2. **Causality & Directionality:** Aggregation is **strictly fine-to-coarse**. Attempting coarse-to-fine aggregation (e.g., aggregating 5m to 1m, or 1D to 1h) immediately raises `CandleAggregationError` / `ValueError`.
3. **Mathematical OHLCV Integrity:**
   $$\text{Open} = \text{Open}_{\text{first}}$$
   $$\text{High} = \max(\text{High}_i)$$
   $$\text{Low} = \min(\text{Low}_i)$$
   $$\text{Close} = \text{Close}_{\text{last}}$$
   $$\text{Volume} = \sum \text{Volume}_i$$
4. **Forming vs. Completed Bar Distinction:** Completed historical candles have `is_complete=True`. The current active bucket during live market hours is tagged `is_complete=False` and recomputed dynamically on each tick without mutating committed historical records.

---

## 3. NSE Session Alignment & Boundary Handling

The National Stock Exchange of India (NSE) normal market hours operate from 09:15 to 15:30 IST (375 minutes total):

- **Opening Boundary:** Exactly 09:15:00 IST. Ticks or bars before 09:15 are categorized as pre-market or unverified reference data.
- **Hourly Alignment:** Because 375 minutes is not evenly divisible by 60 ($375 = 6 \times 60 + 15$), standard hourly engines fail. The `MultiTimeframeCandleEngine` segments the session deterministically:
  - Bar 1: 09:15 – 10:15 IST (12 5m bars)
  - Bar 2: 10:15 – 11:15 IST (12 5m bars)
  - Bar 3: 11:15 – 12:15 IST (12 5m bars)
  - Bar 4: 12:15 – 13:15 IST (12 5m bars)
  - Bar 5: 13:15 – 14:15 IST (12 5m bars)
  - Bar 6: 14:15 – 15:15 IST (12 5m bars)
  - Bar 7: 15:15 – 15:30 IST (3 5m bars, special closing session bar)
- **Daily Alignment:** Starts at 09:15:00 IST and closes at 15:30:00 IST.

---

## 4. API Endpoints & Contract Integration

### 1. `GET /api/stocks/{symbol}/candles?timeframe={tf}`
Returns multi-timeframe candle records with completeness and model readiness metadata:
```json
{
  "symbol": "ITC",
  "timeframe": "15m",
  "candle_count": 25,
  "data_source": "AGGREGATED_FROM_5M",
  "candles": [
    {
      "timestamp": "2026-10-30T09:15:00+05:30",
      "open": 450.0,
      "high": 452.5,
      "low": 449.0,
      "close": 451.2,
      "volume": 32500.0,
      "is_complete": true
    }
  ],
  "model_readiness": { ... }
}
```

### 2. `GET /api/market?symbol={symbol}&timeframe={tf}`
Powers the Desktop Stock Details & Intelligence Workspace. Forwards `timeframe` to `build_market_dashboard`, dynamically calculating indicators (EMA 9/20/50, VWAP, RSI 14, ATR 14, MACD, Bollinger Bands) for the selected timeframe.

---

## 5. Verification & Test Suite Summary

The multi-timeframe pipeline is verified across unit, integration, and UI regression tests:

- `tests/market/test_multi_timeframe_engine.py`: 9 passed
  - Timeframe resolution conversion
  - Rejection of coarse-to-fine aggregation
  - 5m to 15m, 1h, and 1D aggregation
  - Mathematical OHLCV verification
  - Deduplication and chronological sorting
  - Thread-safe engine singleton
- `tests/market_data/test_model_data_requirements.py`: 8 passed
  - Model registry lookups and validation
  - Fail-closed inference on insufficient historical bars
- `tests/desktop/test_stock_details_workspace.py`: 38 passed
  - Multi-timeframe REST API validation (1m, 5m, 15m, 1h, 1D)
  - HTML UI cards, responsive grid, and timeframe button switching
- Full test suite: 153 tests passing across market, desktop, and ML integration.

