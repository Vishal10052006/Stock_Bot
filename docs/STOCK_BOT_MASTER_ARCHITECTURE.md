# STOCK_BOT — MASTER SYSTEM ARCHITECTURE
**Document Identifier:** `ARCH-STOCKBOT-2026-V1`  
**Security Level:** OBSERVATION_ONLY  
**Physical Broker Lock:** ENFORCED (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)

---

## 1. Architectural Philosophy

STOCK_BOT is architected as an **asymmetric decision-support engine**:
1. **Automated Ingestion, Observation & Inference:** Complete end-to-end data ingestion, candle rollover, feature reconstruction, regime classification, and probabilistic inference operate continuously and autonomously.
2. **Deterministic Risk Gating:** Strict mathematical and risk rules govern all recommendations; if market data is stale, risk/reward is $<1.5$, or news risk is active, the system fails closed to `NO_TRADE`.
3. **Manual Human Execution:** The bot **never** places, modifies, or cancels broker orders. Trade execution is strictly performed manually by the human trader.
4. **Post-Trade Empirical Verification:** Actual user executions (entered manually or via screenshot OCR) are matched against recommendations to analyze slippage, discipline, and execution fidelity.

```
       +-------------------------------------------------------------+
       |                  UPSTOX WEBSOCKET V3 FEED                   |
       |      Protobuf Binary Stream (Mode: Full Market Quote)       |
       +------------------------------+------------------------------+
                                      |
                                      v
       +-------------------------------------------------------------+
       |             AUTHORITATIVE MARKET DATA PIPELINE              |
       |  - Raw Tick Logging (`observation_ticks.jsonl`)             |
       |  - Deduplication & Anomaly Gating (`rejected_ticks.jsonl`)  |
       |  - 5-Minute Candle Aggregation (75 bars/symbol/day)         |
       |  - Forming Candle Reconstruction (`recovery_state.json`)   |
       |  - Continuity Tracking (Outage accounting)                  |
       +------------------------------+------------------------------+
                                      |
                                      v
       +-------------------------------------------------------------+
       |             FEATURE & REGIME RECONSTRUCTION                 |
       |  - Trend (EMA 9/20/50, VWAP, SuperTrend)                    |
       |  - Momentum (RSI 14, MACD)                                  |
       |  - Volatility & Noise (ATR 14, Realized Volatility)         |
       |  - Market Structure (Swing Highs/Lows, Liquidity Zones)     |
       |  - Benchmark Regime (NIFTY 50 PIT Trend & Volatility)       |
       +------------------------------+------------------------------+
                                      |
                                      v
       +-------------------------------------------------------------+
       |               PREDICTION & STRATEGY ENGINE                  |
       |  - v2.5-prod-champion (Locked Production Model)             |
       |  - Candidate C5 (Frozen Benchmark Baseline, 31 Sessions)    |
       |  - Candidate C6 (NIFTY 50 Regime Filter, 0/30 Sessions)     |
       |  - Candidate C9 (Regime + Obstacle Filter, 0/50 Trades)     |
       |  - Multi-Timeframe Confirmation (15m + 5m)                  |
       +------------------------------+------------------------------+
                                      |
                                      v
       +-------------------------------------------------------------+
       |                  AUTHORITATIVE RISK GATE                    |
       |  - Minimum Risk/Reward Ratio >= 1.5:1                       |
       |  - Structure-Aware Stop Loss (>= 1.5x ATR buffer)           |
       |  - Maximum Risk per Trade <= 1.0% of Capital                |
       |  - Friction Decomposition (STT, Exchange, Stamp, GST, Slip) |
       |  - Economic Edge Expectancy Gating (> 2x Roundtrip Friction)|
       |  - News Risk Gate (M3 Breaking News Blocker)                |
       +------------------------------+------------------------------+
                                      |
                   +------------------+------------------+
                   |                                     |
         Qualifies |                                     | Rejection / Stale
                   v                                     v
       +-----------------------+             +-----------------------+
       |  RECOMMENDATION: BUY  |             | RECOMMENDATION:       |
       |  or SHORT             |             | NO_TRADE              |
       +-----------+-----------+             +-----------+-----------+
                   |                                     |
                   +------------------+------------------+
                                      |
                                      v
       +-------------------------------------------------------------+
       |                 IMMUTABLE RECOMMENDATION STORE              |
       |  - Append-only JSONL (`recommendations.jsonl`)              |
       |  - SHA-256 Cryptographic Hash per Decision                  |
       |  - Explanatory Rationale, Supporting & Invalidation Evidence|
       +------------------------------+------------------------------+
                                      |
                                      v
       +-------------------------------------------------------------+
       |                    HUMAN DECISION DESK                      |
       |  - Desktop UI (Port 42335)                                  |
       |  - Raj Jarvis Conversational Assistant (`/api/chat`)        |
       |  - Zero Automated Orders (Strict Manual Trader Execution)   |
       +------------------------------+------------------------------+
                                      |
                                      v
       +-------------------------------------------------------------+
       |               USER TRADE RECONCILIATION & AUDIT             |
       |  - Screenshot OCR Extraction (`screenshot_extractor.py`)    |
       |  - User Trade Journaling (`user_trades.jsonl`)              |
       |  - Trade Comparison (Slippage, R:R realized vs predicted)   |
       |  - Error Investigation Bridge (Attribution Analysis)        |
       +-------------------------------------------------------------+
```

---

## 2. Ingestion Subsystem: Authoritative Market Data Pipeline

Located in `trading/observation/authoritative_pipeline.py`.

### Components:
1. **WebSocket Client:** Upstox Market Data Feed V3 connecting over TLS to `wss://wsfeeder-api.upstox.com/`. Authenticated via daily bearer token.
2. **Protobuf Decoder:** Ingests binary Google Protobuf messages defined by `MarketDataFeedV3_pb2.py`.
3. **Canonical Universe:** Standardized 5-symbol cash equity universe:
   - `HDFCBANK`: `NSE_EQ|INE040A01034`
   - `BHARTIARTL`: `NSE_EQ|INE397D01024`
   - `ITC`: `NSE_EQ|INE154A01025`
   - `RELIANCE`: `NSE_EQ|INE002A01018`
   - `TCS`: `NSE_EQ|INE467B01029`
   - Configuration SHA-256: `1c4ee5073c17a8b04fb72988031f04acb791ee0776237d3b23139e1087f18c84`
4. **Tick Deduplication:** Rejects duplicate ticks (identical exchange timestamp, LTP, and sequence) with explicit reason code `REJECTED_DUPLICATE`.
5. **5-Minute Candle Aggregator:**
   - Strict 5-minute boundaries aligned with IST cash market: `09:15:00`, `09:20:00`, ..., `15:25:00` (75 candles per symbol; 375 total bars).
   - Ticks arriving during bucket $[T, T + 5\text{m})$ update the in-flight forming candle `(open, high, low, close, volume)`.
   - Upon first tick of bucket $T + 5\text{m}$, the completed candle $T$ is frozen, verified, and appended to `observation_candles.jsonl`.
6. **Forming Candle Recovery:** Persists state to `recovery_state.json` on every tick. On unexpected restart, forming candle state is restored without data loss.

---

## 3. Decision Subsystem: Canonical Pipeline

Located in `trading/decision/canonical_pipeline.py`.

### Mandatory 10-Step Sequential Evaluation Sequence:
1. **Market Data Validation:** Verifies feed freshness, non-zero LTP, positive volume, and valid timestamp.
2. **Feature Reconstruction:** Computes technical indicators (VWAP, ATR, EMA, RSI) strictly at decision timestamp (point-in-time causal invariance).
3. **Prediction:** Evaluates machine learning models for directional edge and probability.
4. **Strategy Qualification:** Validates alignment with strategy rules (e.g. TrendBreakout, Regime Filter).
5. **First-Passage Evaluation:** Simulates whether target price or stop-loss price is hit first under historical volatility.
6. **Expected Net Value Calculation:** Computes expected return in basis points after deducting friction.
7. **Support/Resistance Evaluation:** Identifies key structural liquidity zones and swing points.
8. **Obstacle Clearance Evaluation:** Ensures at least $1.5R$ clearance between entry and structural obstacles.
9. **Risk Validation:** Enforces position sizing, maximum loss constraints, and daily loss limits.
10. **Final Decision Generation:** Constructs immutable `CanonicalTradeDecision` (`LONG`, `SHORT`, or `NO_TRADE`).

---

## 4. Risk Subsystem: Authoritative Risk Gate

Located in `trading/risk/engine.py` and `trading/recommendation/service.py`.

### Non-Negotiable Risk Limits:
- **Maximum Risk per Trade:** $1.0\%$ of reference capital ($\le ₹1,000$ on ₹100,000 capital).
- **Structure-Aware Stop-Loss:** Anchored to market structure with minimum $1.5 \times \text{ATR}$ buffer.
- **Minimum Risk/Reward Ratio:** $\ge 1.5:1$.
- **Friction Model:**
  - Brokerage: 2.5 bps (or ₹20 flat)
  - STT: 2.5 bps on sell turnover
  - Exchange turnover charge: 0.60 bps
  - SEBI fee: 0.10 bps
  - Stamp duty: 0.25 bps
  - GST: 0.55 bps (18% on brokerage and exchange charges)
  - Adverse slippage: 2.0 bps entry + 2.0 bps exit
- **Economic Hurdle:** Expected gross edge must exceed $2 \times$ total roundtrip friction.

---

## 5. User Integration Subsystem: Raj Jarvis & Desktop UI

Located in `desktop/server.py` and `jarvis/integrations/trading_assistant.py`.

- **Desktop UI Server:** Embedded Python HTTP server on port 42335 providing web dashboard.
- **Conversational Endpoint:** `POST /api/chat` routes natural language queries directly through `JarvisOrchestrator`.
- **Authoritative Factuality:** Answers queries using live persisted evidence from `.stock_bot_runtime/daily_observation_telemetry.json` and `paper/sessions/session_evidence_ledger.jsonl`.
- **Zero Fabrication:** Never estimates or fabricates telemetry or session results.
