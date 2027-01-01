# PHASE 4.17 RUNTIME INTEGRATION REPORT: AUTHORITATIVE WEBSOCKET SCHEDULER

## 1. Architectural Overview
Phase 4.17 integrates the authoritative market data WebSocket pipeline directly into the core production scheduler runtime (`trading/observation/daily_scheduler.py`). This eliminates the architectural dichotomy between the standalone test probe and the production process.

```
       +-------------------------------------------------------------+
       |             DailyObservationScheduler (Production PID)      |
       |                                                             |
       |  +---------------------+        +-------------------------+ |
       |  |  POSIX Exclusive    |        | Approved Universe (N=5) | |
       |  |  Lock (fcntl.flock) |        | SHA-256: 1c4ee5073c...  | |
       |  +---------------------+        +-------------------------+ |
       |                                                             |
       |  +-------------------------------------------------------+  |
       |  |  UpstoxMarketFeed (Market Data Feed V3 WebSocket)     |  |
       |  |  Subscriptions: HDFCBANK, BHARTIARTL, ITC,            |  |
       |  |                 RELIANCE, TCS                         |  |
       |  +-------------------------------------------------------+  |
       |                             | (Binary Protobuf Frames)      |
       |                             v                               |
       |  +-------------------------------------------------------+  |
       |  |         AuthoritativeMarketDataPipeline               |  |
       |  |  - MarketDataFeedV3_pb2 Parser                        |  |
       |  |  - Deduplication & Sequence Validation                |  |
       |  |  - Latency Calculation (Receive UTC - Exchange UTC)   |  |
       |  |  - 5-Minute Candle Aggregator                         |  |
       |  +-------------------------------------------------------+  |
       |                             |                               |
       |         +-------------------+-------------------+           |
       |         |                   |                   |           |
       |         v                   v                   v           |
       |  [observation_ticks] [rejected_ticks]  [observation_candles]|
       |                                                             |
       |  +-------------------------------------------------------+  |
       |  |  Telemetry Synchronizer (daily_observation_telemetry)  |  |
       |  |  - Real OS PID & Uptime (seconds)                      |  |
       |  |  - Real Committed Tick & Bar Counts                   |  |
       |  |  - Per-Symbol Freshness (Age in seconds)              |  |
       |  |  - Empirical Latency Percentiles (Min, P50, P90, Max)  |  |
       |  +-------------------------------------------------------+  |
       +-------------------------------------------------------------+
```

---

## 2. Component Integration Details

### 2.1 Upstox Market Data Feed V3 Ingestion
In `trading/observation/daily_scheduler.py`, `DailyObservationScheduler.execute_session()` instantiates `UpstoxMarketFeed` using credentials from `UpstoxFeedConfig.from_env()`.
- The feed establishes a secure WebSocket connection to Upstox Market Data Feed V3.
- Subscriptions are registered for the 5 canonical symbols mapped via `UpstoxInstrumentMapper`:
  - `HDFCBANK` -> `NSE_EQ|INE040A01034`
  - `BHARTIARTL` -> `NSE_EQ|INE397D01024`
  - `ITC` -> `NSE_EQ|INE154A01025`
  - `RELIANCE` -> `NSE_EQ|INE002A01018`
  - `TCS` -> `NSE_EQ|INE467B01029`
- As binary frames arrive on the WebSocket, each frame is passed to `AuthoritativeMarketDataPipeline.process_raw_protobuf_frame(raw_bytes)`.

### 2.2 Strict Namespace Separation
All outputs are partitioned into deterministic directory structures:
- **Production Prospective Observation:**
  ```
  .stock_bot_runtime/production_observation/{session_id}/
  ├── observation_ticks.jsonl      # Accepted genuine ticks with payload hashes
  ├── observation_candles.jsonl    # Completed 5-minute OHLCV candles
  └── rejected_ticks.jsonl         # Deduplicated or invalid ticks with reason
  ```
- **Live Verification Probes (Non-Production):**
  ```
  .stock_bot_runtime/test_live_observation/
  ```
- **Telemetry State:**
  ```
  .stock_bot_runtime/daily_observation_telemetry.json
  .stock_bot_runtime/daily_scheduler_status.json
  ```

### 2.3 Durable Persistence Guarantees
- Each accepted tick is written to `observation_ticks.jsonl` and immediately flushed to disk before in-memory counters or telemetry increments.
- Rejected ticks (e.g. duplicate sequence/timestamp) are appended to `rejected_ticks.jsonl` with their rejection reason (`REJECTED_DUPLICATE`).
- 5-minute candles are completed only upon the arrival of a tick crossing the 5-minute boundary (`timestamp >= current_bar_start + 300s`) or upon formal session sealing, and appended to `observation_candles.jsonl`.

### 2.4 Telemetry Synchronization
The scheduler polls `AuthoritativeMarketDataPipeline.get_telemetry_snapshot()` every iteration. Telemetry JSON fields include:
- `pid`: Real OS process ID (`os.getpid()`)
- `uptime_seconds`: Continuous elapsed process runtime
- `tick_count`: Matches the exact line count of `observation_ticks.jsonl`
- `candle_counts_by_symbol`: Exact completed candle counts per symbol
- `symbol_freshness`: Last tick timestamp and age in seconds for each symbol
- `latency_statistics`: Empirical percentiles calculated from genuine live samples
- `candidate_signal_accounting`: Signals and rejection reasons for C5, C6, and C9
- `live_broker_locked`: Strictly `true`

---

## 3. Approved Universe Configuration
- **Symbols (N=5):** `['HDFCBANK', 'BHARTIARTL', 'ITC', 'RELIANCE', 'TCS']`
- **Universe Config Hash:** `1c4ee5073c17a8b04fb72988031f04acb791ee0776237d3b23139e1087f18c84`
- Any tick received for an unapproved or unsubscribed symbol is rejected under `REJECTED_UNSUBSCRIBED`.
