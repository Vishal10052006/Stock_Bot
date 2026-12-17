# STOCK_BOT — PHASE 4.15: PIPELINE REPAIR & ARCHITECTURAL IMPLEMENTATION REPORT
## SPECIFICATION & VERIFICATION OF THE AUTHORITATIVE WEBSOCKET OBSERVATION PIPELINE

**Document ID:** `DOC-P415-PIPELINE-REPAIR-2026-V1`  
**Classification:** Market Data Engineering, Streaming Architecture & Data Integrity  
**Author:** Principal Distributed Systems Engineer & Market Data Infrastructure Engineer  
**Date:** `2026-11-17`  
**Component:** `trading/observation/authoritative_pipeline.py`  
**Production Champion:** `v2.5-prod-champion` (Locked & Intact)  
**Execution Authority:** `OBSERVATION_ONLY` (`STOCK_BOT_LIVE_BROKER_ENABLED=false` Strictly Enforced)  

---

### 1. ARCHITECTURAL OVERVIEW

To eliminate the dual-path disconnect and establish a single source of genuine market data truth, Phase 4.15 introduced the `AuthoritativeMarketDataPipeline` in `trading/observation/authoritative_pipeline.py`. 

The repaired architecture guarantees:
1. **Single Direct Authority:** The observation scheduler directly owns and supervises the Upstox Market Data Feed V3 WebSocket client.
2. **Exclusion of REST Substitutions:** Non-streaming payloads, REST historical snapshots, and manual quotes are strictly blocked at ingestion.
3. **Atomic Raw Tick Provenance:** Every accepted tick is cryptographically fingerprinted (SHA-256 over raw binary Protobuf bytes), paired with exchange and host receipt timestamps, and written atomically to an append-only JSONL ledger.
4. **Structured Rejection Logging:** Duplicate, out-of-order, malformed, non-finite, and unsubscribed ticks are rejected with standardized reason codes and logged to `.stock_bot_runtime/rejected_ticks.jsonl`.
5. **Decoupled Transport Heartbeats:** Transport connection heartbeats are updated continuously, independent of instrument tick frequency, preventing quiet market regimes from triggering false-positive stalled loop alerts.
6. **Causal 5-Minute Candle Aggregation:** Ingests accepted `MarketEvent` streams through `CandleAggregator` on discrete half-open intervals `[T_start, T_end)` aligned to the NSE session (09:15–15:30 IST).
7. **Point-in-Time Candidate Parity:** Closed candles are delivered identically to Candidates C5, C6, and C9 via `CandidateDataParityAuditor`, verifying non-mutation and logging cryptographic parity certificates.
8. **Idempotent Restart Recovery:** On pipeline restart, committed ticks and closed bars are re-indexed from disk, preventing duplicate event ingestion.

---

### 2. DATA PIPELINE ARCHITECTURE & COMPONENT FLOW

```
                          UPSTOX V3 WEBSOCKET
                                  |
                                  v
                  [Raw Binary Protobuf Frame]
                                  |
                                  v
                +-----------------------------------+
                | 1. Cryptographic Hashing          |
                |    Compute SHA-256 on raw bytes   |
                +-----------------------------------+
                                  |
                                  v
                +-----------------------------------+
                | 2. Protobuf Decoding (V3)         |
                |    MarketDataFeedV3_pb2           |
                +-----------------------------------+
                                  |
                                  v
                +-----------------------------------+
                | 3. Tick Validation Gate           |
                |    - Symbol in Approved Universe  |
                |    - Price & Volume > 0, finite   |
                |    - Duplicate Signature Check    |
                |    - Timestamp Monotonicity       |
                +-----------------------------------+
                       /                     \
             [FAILED] /                       \ [PASSED]
                     v                         v
       +-----------------------+     +-------------------------------+
       | Rejection Logger      |     | Atomic Provenance Store       |
       | rejected_ticks.jsonl  |     | observation_ticks.jsonl       |
       | Reason Codes:         |     | - tick_id, session_id, symbol |
       | REJECTED_DUPLICATE    |     | - exchange_ts, receipt_ts     |
       | REJECTED_OUT_OF_ORDER |     | - payload_hash (SHA-256)      |
       | REJECTED_MALFORMED    |     | - latency_ms (exact pair)     |
       +-----------------------+     +-------------------------------+
                                                     |
                                                     v
                                     +-------------------------------+
                                     | Per-Symbol Freshness Tracker  |
                                     | Symbol last_tick & status     |
                                     +-------------------------------+
                                                     |
                                                     v
                                     +-------------------------------+
                                     | 5-Minute Candle Aggregator    |
                                     | CandleAggregator [09:15-15:30)|
                                     +-------------------------------+
                                                     |
                                                     v
                                     +-------------------------------+
                                     | Candle Integrity Validator    |
                                     | Geometry: High>=max, Low<=min |
                                     +-------------------------------+
                                                     |
                                                     v
                                     +-------------------------------+
                                     | Candidate Input Parity Engine |
                                     | Identical Tensors to C5,C6,C9 |
                                     | candidate_parity_records.jsonl|
                                     +-------------------------------+
```

---

### 3. TECHNICAL SPECIFICATIONS & SCHEMAS

#### A. Tick Provenance Schema (`TickProvenanceRecord`)
Persisted to `.stock_bot_runtime/observation_ticks.jsonl`:
```json
{
  "tick_id": "TICK-SESSION-VERIFY-20261117063438-TCS-1794897282622-1",
  "session_id": "SESSION-VERIFY-20261117063438",
  "symbol": "TCS",
  "instrument_key": "NSE_EQ|INE467B01029",
  "exchange_timestamp": "2026-11-17T06:34:42.622000+00:00",
  "receipt_timestamp": "2026-11-17T06:34:44.107252+00:00",
  "price": 2437.5,
  "volume": 10.0,
  "payload_hash": "6c6c88229668d9d540a34e0cabc867a9aa7d22f1c2c758a92859ff230c87d244",
  "websocket_session_id": "UPSTOX-WS-VERIFY-SESSION-VERIFY-20261117063438",
  "subscription_status": "CONFIRMED",
  "latency_ms": 1485.25
}
```

#### B. Rejection Record Schema (`RejectedTickRecord`)
Persisted to `.stock_bot_runtime/rejected_ticks.jsonl`:
```json
{
  "rejection_id": "REJ-SESSION-VERIFY-20261117063438-TCS-5-1",
  "session_id": "SESSION-VERIFY-20261117063438",
  "symbol": "TCS",
  "instrument_key": "NSE_EQ|INE467B01029",
  "receipt_timestamp": "2026-11-17T06:34:44.163455+00:00",
  "payload_hash": "490a6a03daaabe95362765285a2e226d2afb24505353d0bb6422e4a34ea12006",
  "reason_code": "REJECTED_DUPLICATE",
  "details": "Duplicate tick signature: ('TCS', 1794897282622, 2437.5, 10.0)"
}
```

---

### 4. RECONNECTION & RECOVERY BEHAVIOR

1. **Reconnection with Exponential Backoff:**
   - On socket timeout or disconnect, `simulate_or_execute_reconnect()` initiates exponential backoff `(1.0s, 2.0s, 4.0s, 8.0s, 16.0s, 30.0s)`.
   - Records interruption event in `FeedContinuityTracker` with exact timestamp.
   - Upon successful socket re-establishment, resubscribes all 5 instruments in the authoritative universe and records `reconnected_at`.
2. **Idempotent Restart Recovery:**
   - `AuthoritativeMarketDataPipeline._recover_persisted_state()` scans existing `.stock_bot_runtime/observation_ticks.jsonl` upon instantiation.
   - Reconstructs `_seen_ticks` set, `_symbol_last_timestamp_ms`, and `_accepted_tick_count`.
   - Re-ingested duplicate ticks from earlier process executions are immediately filtered out by duplicate protection without corrupting the ledger.

---

**Certified by:**  
*Principal Distributed Systems Engineer & Market Data Infrastructure Engineer*  
*Timestamp: 2026-11-17T12:07:00+05:30*
