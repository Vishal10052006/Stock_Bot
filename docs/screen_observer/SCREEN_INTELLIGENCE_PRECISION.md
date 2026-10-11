# Screen Intelligence — Milestone 2 Layout & Precision Reference

## Overview

Milestone 2 enhances the Screen Intelligence subsystem with layout-aware chart detection, sub-panel segmentation (price chart vs. indicator panels), robust timeframe extraction, and normalized coordinate anchoring.

---

## 1. Supported Chart Layouts

| Layout Type | Description | Anchor & Split Mechanism | Status / Failure Fallback |
| :--- | :--- | :--- | :--- |
| **`single`** | Single chart (TradingView or Upstox standard layout) occupying the primary window area. | Post-header bounding box. Sub-panels segmented by horizontal splitters. | Fails to `ambiguous` if edge density < 0.008 or candle count = 0. |
| **`split_horizontal`** | 2 side-by-side charts (e.g. 5m chart left, 15m chart right). | Vertical center divider detection with candle presence verified on both left and right sides. | Degrades to `single` if one side lacks candle structures. |
| **`split_vertical`** | 2 stacked charts (e.g. Daily chart top, 5m chart bottom). | Horizontal center divider detection with candle presence verified on both top and bottom halves. | Reclassified as `single` with indicator sub-panels if lower half contains no candles. |
| **`upstox_dock`** | Upstox Desktop layout with left watchlist, top controls, center chart, and bottom order/dock panel. | Left watchlist boundary (12–30% W) and bottom dock boundary (65–90% H) detected via vertical/horizontal edge profiling. | Falls back to window metadata bounds if chart pixels are obscured or loading. |

---

## 2. Sub-Panel (Indicator Panel) Segmentation

- **Main Price Panel (`main_price`)**:
  - Contains candlestick plots, moving averages (EMA/SMA), SuperTrend, and Bollinger Bands.
  - Type: `price`.
- **Sub-Panels (`subpanel_1`, `subpanel_2`, ...)**:
  - Located below main price chart, divided by dark horizontal splitter lines spanning >= 65% of chart width.
  - Contains oscillator indicators (RSI, MACD, Volume sub-panel).
  - Type: `indicator`.
- **Spatial Token Assignment**:
  - OCR tokens are spatially mapped to panel bounding boxes via token centroid coordinates `(cx, cy)`.
  - Indicator parameters are extracted from labels (e.g. `EMA(20, close)` -> `("20",)`).
  - Visible numbers adjacent to indicator labels are captured as `numerical_value` with `is_authoritative = False`. They **never** replace authoritative market feed data.

---

## 3. Timeframe Normalization & Safeguards

- **Minute Intervals**: `1m`, `3m`, `5m`, `10m`, `15m`, `30m`, `45m`, `60m`, `75m`, `120m`, `240m`. (Uppercase minute like `5M` normalizes to `5m`).
- **Hour Intervals**: `1h`, `2h`, `3h`, `4h`, `6h`, `8h`, `12h`, `24h`.
- **Day Intervals**: `1D`, `2D`, `3D`, `5D` (accepts `Daily`, `1d`, `1day`).
- **Week Intervals**: `1W`, `2W` (accepts `Weekly`, `1w`, `1week`).
- **Month Intervals**: `1M`, `3M`, `6M`, `12M` (accepts `Monthly`, `1mo`, `1month`).
- **Safeguards Against Collision**:
  - `1M` with exact capital `M` is normalized to `1M` (month); `1m` with lowercase `m` is normalized to `1m` (minute).
  - Volume/turnover numbers (`Vol 10M`, `Volume 25M`, `1.5M`, `2.4m`, `100M shares`) are rejected.
  - Standalone digits (`15`, `77`) without valid units are rejected.

---

## 4. Coordinate Anchoring & Resizing

- All panels and chart bounding boxes provide normalized coordinates:
  $$\text{norm\_bbox} = \left(\frac{\text{left}}{W}, \frac{\text{top}}{H}, \frac{\text{width}}{W}, \frac{\text{height}}{H}\right) \in [0.0, 1.0]$$
- Invariant across display scaling, DPI changes, window resizing, and multi-monitor configurations.

---

## 5. Frame Cache Invalidation

- Frame cache keys are compounded:
  $$\text{cache\_key} = (\text{frame\_hash}, \text{target\_window\_geometry}, \text{ocr\_config})$$
- Modifying OCR configuration (`psm`, `scale`, `min_confidence`, `language`) or target window geometry immediately invalidates the cache even if image pixels remain identical.

---

## 6. Known Limitations

1. **Custom / 3+ Split Layouts**: 3-chart or 4-chart quad layouts default to `"single"` with sub-panel segmentation or `"ambiguous"` if dividers cannot be cleanly resolved.
2. **Severely Occluded Windows**: If another desktop window covers >= 50% of the target window, the region detector marks `status="occluded"` or `status="ambiguous"`.
3. **Observation-Only Boundary**: Screen intelligence never creates broker orders or bypasses Risk/Execution (`broker_orders = 0`, live broker lock preserved).

