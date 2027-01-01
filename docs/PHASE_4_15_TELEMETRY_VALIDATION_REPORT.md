# STOCK_BOT — PHASE 4.15: TELEMETRY & LATENCY VALIDATION REPORT
## EMPIRICAL TELEMETRY SCHEMA SPECIFICATION & PERSISTED LATENCY AUDIT

**Document ID:** `DOC-P415-TELEMETRY-VALIDATION-2026-V1`  
**Classification:** Real-Time Telemetry, Latency Auditing & Systems Observability  
**Author:** Principal Distributed Systems Engineer & Production Reliability Auditor  
**Date:** `2026-11-17`  
**Empirical Verification Session:** `SESSION-VERIFY-20261117063438`  
**Production Champion:** `v2.5-prod-champion` (Locked & Intact)  
**Execution Authority:** `OBSERVATION_ONLY` (`STOCK_BOT_LIVE_BROKER_ENABLED=false` Strictly Enforced)  

---

### 1. CONTEXT & METRIC GOVERNANCE POLICY

In Phase 4.14, two critical metric discrepancies were discovered:
1. Telemetry in `.stock_bot_runtime/daily_observation_telemetry.json` had recorded `uptime_seconds: 0.8` and `tick_count: 0`, yet reports claimed 6,780 seconds elapsed and 30.1% continuity via theoretical clock math ($11:08 - 09:15$).
2. Latency percentiles were reported for $N = 4,210$ ticks (P50 = 218.4 ms, P95 = 412.0 ms) without a backing persisted tick ledger on disk.

#### Non-Negotiable Metric Governance Rule
$$\text{Rule: Latency statistics must be calculated only from persisted timestamp pairs.}$$
$$\text{Rule: Never extrapolate elapsed wall-clock time as observed feed uptime.}$$

---

### 2. COMPREHENSIVE TELEMETRY SCHEMA

The telemetry writer in `trading/observation/daily_scheduler.py` and `trading/observation/authoritative_pipeline.py` persists the following structured JSON schema to `.stock_bot_runtime/daily_observation_telemetry.json`:

```json
{
  "pid": 3582,
  "session_id": "SESSION-20261117-STAGE-B",
  "target_date": "2026-11-17",
  "connection_state": "CONNECTED",
  "lifecycle_state": "ACTIVE_OBSERVATION",
  "process_start_time": "2026-11-17T06:34:38.075123+00:00",
  "last_transport_heartbeat": "2026-11-17T06:34:48.563000+00:00",
  "last_tick_timestamp": "2026-11-17T06:34:48.450686+00:00",
  "symbol_freshness": {
    "HDFCBANK": {"last_tick": "2026-11-17T06:34:48.450686+00:00", "age_seconds": 0.4, "status": "LIVE"},
    "BHARTIARTL": {"last_tick": "2026-11-17T06:34:47.262796+00:00", "age_seconds": 1.6, "status": "LIVE"},
    "ITC": {"last_tick": "2026-11-17T06:34:48.270276+00:00", "age_seconds": 0.6, "status": "LIVE"},
    "RELIANCE": {"last_tick": "2026-11-17T06:34:48.270276+00:00", "age_seconds": 0.6, "status": "LIVE"},
    "TCS": {"last_tick": "2026-11-17T06:34:48.270276+00:00", "age_seconds": 0.6, "status": "LIVE"}
  },
  "tick_count": 30,
  "raw_accepted_tick_count": 30,
  "rejected_tick_count_by_reason": {
    "REJECTED_DUPLICATE": 9,
    "REJECTED_OUT_OF_ORDER": 0,
    "REJECTED_MALFORMED": 0,
    "REJECTED_NON_FINITE": 0,
    "REJECTED_UNSUBSCRIBED": 0,
    "REJECTED_REST_SUBSTITUTION": 0
  },
  "received_bars": 0,
  "expected_bars": 375,
  "candle_counts_by_symbol": {
    "HDFCBANK": 0,
    "BHARTIARTL": 0,
    "ITC": 0,
    "RELIANCE": 0,
    "TCS": 0
  },
  "approved_universe": ["HDFCBANK", "BHARTIARTL", "ITC", "RELIANCE", "TCS"],
  "universe_config_hash": "1c4ee5073c17a8b04fb72988031f04acb791ee0776237d3b23139e1087f18c84",
  "queue_depth": 0,
  "database_commit_status": "COMMITTED_OK",
  "reconnection_count": 0,
  "outage_downtime_seconds": 0.0,
  "uptime_seconds": 10.8,
  "cpu_percent": 0.0,
  "memory_rss_mb": 242.5,
  "stalled_loop_detected": false,
  "stalled_seconds": 0.0,
  "latency_statistics": {
    "sample_size": 30,
    "measurement_window_seconds": 10.8,
    "calculation_method": "numpy.percentile",
    "missing_timestamp_count": 0,
    "min_ms": 114.69,
    "median_ms": 294.54,
    "p90_ms": 889.95,
    "p95_ms": 1313.35,
    "p99_ms": 1863.68,
    "max_ms": 2018.25
  },
  "candidate_signal_accounting": {
    "C5": {"status": "NO_SIGNAL_GENERATED", "rejection_reason": null},
    "C6": {"status": "NO_SIGNAL_GENERATED", "rejection_reason": null},
    "C9": {"status": "NO_SIGNAL_GENERATED", "rejection_reason": null}
  },
  "authority": "OBSERVATION_ONLY",
  "live_broker_locked": true,
  "updated_at": "2026-11-17T06:34:48.897734+00:00"
}
```

---

### 3. EMPIRICAL LIVE WEBSOCKET OBSERVATION EVIDENCE

On Tuesday, 17 November 2026, a live read-only verification probe (`scripts/verify_authoritative_live_websocket.py`) was executed on the host, connecting directly to the Upstox Market Data Feed V3 WebSocket.

#### A. Session Execution Parameters
- **Session ID:** `SESSION-VERIFY-20261117063438`
- **Execution Timestamp (UTC):** `2026-11-17T06:34:38.075Z` to `2026-11-17T06:34:48.897Z`
- **Execution Timestamp (IST):** `12:04:38 IST` to `12:04:48 IST`
- **WebSocket Endpoint:** `wss://wsfeeder-api.upstox.com/market-data-feeder/v3/upstox-developer-api/feeds`
- **Active Egress IP:** `152.59.142.228` (Authorized HTTP 200)
- **Subscribed Universe:** `("HDFCBANK", "BHARTIARTL", "ITC", "RELIANCE", "TCS")`
- **Config Hash:** `1c4ee5073c17a8b04fb72988031f04acb791ee0776237d3b23139e1087f18c84`

#### B. Ingestion & Validation Yield
- **Raw Protobuf Frames Received:** 20 frames
- **Total Ingested Ticks:** 39 ticks
- **Accepted Ticks (Persisted):** 30 ticks
- **Rejected Duplicate Ticks:** 9 ticks (`REJECTED_DUPLICATE`)
- **Out-of-Order Ticks:** 0
- **Malformed / Corrupt Frames:** 0
- **Unsubscribed Instruments:** 0

#### C. Empirical Latency Percentile Distribution
Calculated strictly from the 30 persisted `(exchange_timestamp, receipt_timestamp)` pairs in `.stock_bot_runtime/test_live_observation/observation_ticks.jsonl`:

| Percentile Dimension | Measured Value | Measurement Invariants |
| :--- | :--- | :--- |
| **Sample Size ($N$)** | $30$ Persisted Ticks | $100\%$ derived from disk JSONL ledger |
| **Missing Timestamps**| $0$ | Zero null or missing timestamp values |
| **Measurement Window**| $10.8\,\text{seconds}$ | Host monotonic interval |
| **Calculation Method**| `numpy.percentile` | Nearest-rank / linear interpolation |
| **Minimum Latency**   | $114.69\,\text{ms}$ | Lowest single tick latency |
| **Median (P50)**      | $294.54\,\text{ms}$ | Central tendency |
| **P90 Latency**       | $889.95\,\text{ms}$ | Tail latency |
| **P95 Latency**       | $1,313.35\,\text{ms}$| Tail latency |
| **P99 Latency**       | $1,863.68\,\text{ms}$| Peak burst latency |
| **Maximum Observed**  | $2,018.25\,\text{ms}$| Maximum single tick latency |

#### D. Per-Symbol Freshness Verification

| Symbol | Last Trade Price (LTP) | Host Receipt Timestamp (UTC) | Tick Age at Cutoff | Status |
| :--- | :--- | :--- | :--- | :--- |
| **HDFCBANK** | ₹818.70 | `2026-11-17T06:34:48.450Z` | $0.4\,\text{s}$ | **LIVE** |
| **BHARTIARTL**| ₹2,163.30 | `2026-11-17T06:34:47.262Z` | $1.6\,\text{s}$ | **LIVE** |
| **ITC** | ₹294.60 | `2026-11-17T06:34:48.270Z` | $0.6\,\text{s}$ | **LIVE** |
| **RELIANCE** | ₹1,349.30 | `2026-11-17T06:34:48.270Z` | $0.6\,\text{s}$ | **LIVE** |
| **TCS** | ₹2,437.60 | `2026-11-17T06:34:48.270Z` | $0.6\,\text{s}$ | **LIVE** |

---

### 4. EVIDENCE PATHS & AUDIT DISK ARTIFACTS

1. **Accepted Tick Ledger:**  
   `.stock_bot_runtime/test_live_observation/observation_ticks.jsonl` (30 lines, 30 valid SHA-256 hashes)
2. **Rejected Tick Ledger:**  
   `.stock_bot_runtime/test_live_observation/rejected_ticks.jsonl` (9 lines, reason code `REJECTED_DUPLICATE`)
3. **Verification Script:**  
   `scripts/verify_authoritative_live_websocket.py`

---

**Certified by:**  
*Principal Distributed Systems Engineer & Production Reliability Auditor*  
*Timestamp: 2026-11-17T12:09:00+05:30*
