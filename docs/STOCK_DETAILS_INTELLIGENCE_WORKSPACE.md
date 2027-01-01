# STOCK_BOT — Stock Details & Intelligence Workspace

## 1. Overview & Purpose

The **Stock Details & Intelligence Workspace** upgrades the STOCK_BOT Desktop terminal from a basic chart viewer into an institutional-grade, multi-dimensional intraday trading decision workspace.

When an operator navigates from the **Stock Screener** (or searches/switches any stock), clicking the stock card immediately opens its complete analysis workspace populated with real-time price feeds, quantitative indicators, predictive AI signals, risk management boundaries, news intelligence (including M3 risk gating), simulated trade setup builder, and transparent 6-question explainability.

---

## 2. Navigation & User Workflow

### 2.1 Screener to Workspace Transition
- **Candidate Card Header Click:** Clicking anywhere on a candidate stock card header in the Stock Screener opens the Stock Details workspace for that specific symbol.
- **Explicit Action Button:** Each candidate stock card features an explicit button:
  `📊 Open Stock Details & Intelligence Workspace`
- **Rejection Inspection:** Filtered/rejected candidates also provide an `Open Workspace →` button allowing operators to inspect why borderline stocks failed selection criteria.
- **Workspace Navigation Header:**
  - `← Back to Stock Screener` button immediately restores the screener view without full-page reloads.
  - **Quick Symbol Switcher Pills:** Rapid toggle buttons for key liquid symbols (`ITC`, `RELIANCE`, `HDFCBANK`, `TCS`, `EICHERMOT`, `INFY`).
  - **Search & Switch Input:** Operator input field allowing instant resolution of any NSE symbol (e.g. `SBIN`, `TATAMOTORS`, `BHARTIARTL`).

---

## 3. The 12 Integrated Workspace Dimensions

| Dimension | Description | UI Container / ID |
| :--- | :--- | :--- |
| **1. Stock Overview** | Symbol, company name, sector, industry, live LTP, day high/low, open, previous close, VWAP, volume, RVOL, market cap. | `#market-overview-grid` |
| **2. Technical & Quantitative Analysis** | 9/20/50 EMAs, VWAP, Bollinger Bands, RSI(14), MACD & Signal, ATR(14), RVOL(20), Support/Resistance pivots, market regime badge (`TRENDING_BULLISH`, `RANGING`, etc.). Post-chart-removal streamlined layout flows directly into indicators. | `#market-indicators-card` |
| **3. News & Event Intelligence** | Live corporate news feed with headline, source, sentiment, impact score, and unsuppressed M3 news risk alerts (e.g. `COMMODITY_PRICE_SHOCK_WARN`). | `#market-news-card` |
| **4. Current Market Status Synthesis** | Quantitative state classification (`BULLISH_MOMENTUM`, `BEARISH_EXPANSION`, `NEUTRAL_CONSOLIDATION`) with concrete bulleted rationale. | `#market-status-card` |
| **5. Trade Decision & Setup Builder** | Recommended action (`BUY` / `SELL` / `WAIT` / `NO_TRADE`), directional zone, confirmation checklist, entry price, stop-loss, Target 1/2/3, and risk-to-reward ratio. | `#market-setup-card` |
| **6. Real-Time Pipeline Health** | End-to-end data ingestion latency, tick sequence counters, WebSocket connection status, and drift monitors. | `#market-pipeline-card` |
| **7. Predictive Inference** | 3-class simplex probabilities ($P(\text{Bullish})$, $P(\text{Neutral})$, $P(\text{Bearish})$), model confidence, signal horizon, and non-profitability disclaimer. | `#market-pred-card` |
| **8. Risk & Exposure Control** | Position limit check, volatility circuit status, daily drawdown gauge, and frozen sizing invariant. | `#market-risk-card` |
| **9. Paper Portfolio & Execution** | Simulated paper positions, unfilled paper limit orders, and execution audit log with `[SIMULATED PAPER TRADING]` badge. | `#market-paper-card` |
| **10. Advanced Intelligence Hub** | Tabbed analytical deck containing Smart Insights, 6-factor Trade Quality Scorecard, Market Events calendar, What Changed delta monitor, and Smart Alerts. | `#market-advanced-intel-card` |
| **11. Hypothetical Scenario Simulator** | Interactive slider-based tool allowing operators to simulate hypothetical price movements ($\pm 3\%$) and observe projected stop/target impact. | `#market-advanced-intel-card` |
| **12. Transparent Explainability Matrix** | Structured answers to 6 core operator questions: Why this stock? Why now? What could go wrong? What confirms the move? When to invalidate? What is the edge? | `#market-explainability-card` |

---

## 4. RESTful API Architecture

The backend (`desktop/server.py` and `desktop/read_models.py`) exposes granular REST endpoints for modular querying alongside the composite workspace endpoint:

- `GET /api/stocks/{symbol}`: Full workspace payload combining all 12 dimensions.
- `GET /api/stocks/{symbol}/overview`: Company profile, quotes, session state, and day ranges.
- `GET /api/stocks/{symbol}/analysis`: Chart candles, EMA, VWAP, Bollinger Bands, RSI, MACD, and regime.
- `GET /api/stocks/{symbol}/news`: Up-to-date news feed and M3 news risk evaluation.
- `GET /api/stocks/{symbol}/decision`: Actionable trade setup, entry, stop loss, targets, and confirmation rules.
- `GET /api/stocks/{symbol}/risk`: Position sizing constraints, circuit breaker status, and risk flags.
- `GET /api/stocks/{symbol}/insights`: Smart insights, Trade Quality scorecard, scenario simulator state, and 6-question explainability matrix.
- `GET /api/market?symbol={symbol}`: Backward-compatible endpoint returning the enriched workspace.

---

## 5. Visual Artifacts & Screenshots

High-fidelity terminal captures generated directly from runtime state:

### 5.1 RELIANCE Details & Intelligence Workspace
Notice the prominent unsuppressed M3 News Risk Gate alert (`COMMODITY_PRICE_SHOCK_WARN`), the 6-factor Trade Quality scorecard, trade setup builder, and transparent explainability matrix:

![RELIANCE Stock Details Workspace](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/screenshots/stock_details_workspace_reliance.png)

### 5.2 TCS Details & Intelligence Workspace
Notice the clean intraday quantitative indicator suite, market status synthesis, and risk control bounds:

![TCS Stock Details Workspace](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/screenshots/stock_details_workspace_tcs.png)

---

## 6. Strict Operational & Safety Invariants

1. **Broker Isolation:** `STOCK_BOT_LIVE_BROKER_ENABLED=false` enforced across all endpoints. No live orders are generated or routed.
2. **Observation Authority:** Authority mode remains strictly `OBSERVATION_ONLY`.
3. **Risk Controls:** `RiskConfig(allow_resize=False)` strictly locked.
4. **Partition 4 Holdout:** Holdout partition remains pristine and unaccessed (`P4_FINAL_OUT_OF_SAMPLE_HOLDOUT=SEALED_PRISTINE`).
5. **No Profitability Guarantees:** All predictive model simplex distributions carry the mandatory disclaimer:
   > *"High model confidence indicates historical pattern probability, not guaranteed profitability."*

---

## 7. Symbol-Switching Synchronization & Race-Condition Remediation

### 7.1 Architecture & Root Cause Resolution
During the comprehensive acceptance audit, a high-severity frontend synchronization defect was identified where partial in-place DOM updating (`updateMarketDashboardDOM`) refreshed only price, chart, indicators, and pipeline health on symbol switch, leaving the remaining 6 auxiliary cards (`#market-overview-grid`, `#market-status-card`, `#market-setup-card`, `#market-news-card`, `#market-advanced-intel-card`, `#market-explainability-card`) displaying data from the previously rendered symbol.

This defect was resolved with zero strategy or risk modifications:
1. **Explicit Symbol Identity Tracking:** `RefreshManager.lastRenderedSymbol` tracks the currently mounted symbol.
2. **Atomic Full-Workspace Replacement:** When `returnedSym !== this.lastRenderedSymbol`, `RefreshManager.fetchMarket` atomically re-renders the complete workspace using `renderMarketDashboard(data)` and replaces `#market-dashboard-view.outerHTML`.
3. **Smooth Same-Symbol Updates:** When `returnedSym === this.lastRenderedSymbol`, incremental updates via `updateMarketDashboardDOM` are preserved for high-frequency 1-second price ticks without tearing down the DOM tree.
4. **AbortController Cancellation:** Switching symbols immediately aborts any in-flight request for the previous symbol.
5. **Stale Response Rejection:** Any delayed HTTP response where `returnedSym !== RefreshManager.selectedSymbol` is discarded immediately, preventing out-of-order race conditions.
6. **Fail-Safe Guard in Updater:** `updateMarketDashboardDOM` includes a fail-safe check: if called with a mismatched symbol, it automatically delegates to full atomic rendering.

### 7.2 Multi-Symbol Verification Matrix
All 13 acceptance criteria pass with 100% compliance across `RELIANCE`, `TCS`, `INFY`, and `ITC`.

---

## 8. Live Market Dashboard UI Optimization (Overview Grid Streamlining)

### 8.1 Removal of Redundant Overview Cards
To improve operator focus on live market action and eliminate visual clutter, five redundant cards were completely removed from the visible `#market-overview-grid`:

1. **`Day Range (H / L)`:** Removed from overview. High and low boundaries remain visually and precisely rendered directly on the Candlestick Chart header and SVG scale.
2. **`Open / Prev Close`:** Removed from overview. Historical baseline reference is already incorporated into the real-time `movement-pill` (showing signed points and percentage delta).
3. **`VWAP (Intraday)`:** Removed from overview. **Strictly preserved** in Section 2 (`#market-indicators-card`) and strategy setups as a core technical/quantitative indicator.
4. **`Timeframe`:** Removed from overview. Redundant with the interactive timeframe selector buttons (`1m`, `5m`, `15m`, `1h`, `1D`) rendered directly on `#market-chart-card`.
5. **`Last Candle Time`:** Removed from overview. Candle age and timestamp provenance are already unified within the `Data Freshness` card and candle bar count.

### 8.2 Streamlined 8-Card Operational Information Architecture
The remaining overview consists of **8 core live-market cards** arranged in a balanced $4 \times 2$ responsive grid:

| Grid Position | Card Label | Actionable Operational Content |
| :--- | :--- | :--- |
| **Row 1, Col 1** | **Selected Symbol** | Ticker symbol and full corporate legal identity. |
| **Row 1, Col 2** | **Latest Price** | Real-time LTP, data verification badge (`VERIFIED LIVE` / `CLOSING REFERENCE`), signed points/percentage movement pill, and authoritative data source provenance. |
| **Row 1, Col 3** | **Volume / RVOL** | Cumulative intraday session volume with 20-period relative volume multiplier ($>1.5\text{x}$ breakout / $<0.4\text{x}$ thin liquidity). |
| **Row 1, Col 4** | **Sector / Industry** | Sector classification and industry group membership. |
| **Row 2, Col 1** | **Market Session** | Real-time exchange session state (`OPEN`, `CLOSED`, `PRE_OPEN`) with calendar timing. |
| **Row 2, Col 2** | **Data Freshness** | Quantitative latency age (`LIVE (4s)` or `MARKET_CLOSED (48.3h)`), distinguishing genuine live ticks from closed-session reference data. |
| **Row 2, Col 3** | **Feed Status** | WebSocket / HTTP feed circuit breaker status (`CONNECTED`, `STANDBY`, `CIRCUIT_OPEN`). |
| **Row 2, Col 4** | **Live Execution** | Inviolate broker safety lock token (`LOCKED — 0 live dispatches`). |

### 8.3 Preserved Backend Contracts & Analytical Integrity
- **Zero Backend Deletions:** All fields in `MarketDashboardState` (`price`, `day_high`, `day_low`, `open_price`, `previous_close`, `vwap`, `timeframe`, `candle_timestamp`) remain fully hydrated and exported in REST APIs (`/api/stocks/{symbol}/*`).
- **Technical Intelligence Intact:** VWAP, EMAs, RSI, MACD, Bollinger Bands, ATR, Supertrend, RVOL, Tri-Class Inference, and Risk Gate checks remain fully operational.
- **Responsive Layout:** Responsive CSS rules enforce 4 columns on $\ge 1280\text{px}$, 2 columns on tablets ($\le 1280\text{px}$), and 1 column on mobile devices ($\le 640\text{px}$), completely eliminating layout gaps.

- Switching through symbol pills, search bar, candidate cards, and back navigation.
- Unsuppressed `COMMODITY_PRICE_SHOCK_WARN` alerts isolated strictly to `RELIANCE` and completely absent on other stocks.
- 15 dedicated regression tests passing in `tests/desktop/test_stock_details_symbol_switching_sync.py`.
