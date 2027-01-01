# STOCK_BOT — PHASE 4.13: REAL-TIME OBSERVABILITY & TELEMETRY REPORT
## TELEMETRY SPECIFICATION, CONTINUOUS HEARTBEAT & STALL SURVEILLANCE

**Document ID:** `DOC-P413-OBSERVABILITY-2026-V1`  
**Classification:** Observability Engineering, Telemetry Specifications & Production Monitoring  
**Author:** Principal Site Reliability Engineer & Monitoring Systems Specialist  
**Date:** `2026-11-17`  
**Persistence Path:** `.stock_bot_runtime/daily_observation_telemetry.json`  
**Execution Authority:** `OBSERVATION_ONLY` (`STOCK_BOT_LIVE_BROKER_ENABLED=false` Strictly Enforced)  

---

### 1. OBSERVABILITY ARCHITECTURE

To ensure total transparency into the daily observation pipeline throughout market hours, STOCK_BOT implements a real-time persisted telemetry stream. Every cycle/tick updates `.stock_bot_runtime/daily_observation_telemetry.json`, decoupling real-time monitoring from process state.

```mermaid
flowchart TD
    A["Upstox V3 Feed / Loop"] --> B["Observation Tick"]
    B --> C["Resource Monitor (CPU, RSS Mem)"]
    B --> D["Stall Detector (> 60s Gap)"]
    B --> E["Candle Aggregator Counters"]
    C --> F["Persist Telemetry JSON"]
    D --> F
    E --> F
    F --> G[".stock_bot_runtime/daily_observation_telemetry.json"]
    G --> H["Operator Dashboard & Alert Manager"]
```

---

### 2. TELEMETRY SCHEMA SPECIFICATION

```json
{
  "pid": 32840,
  "session_id": "SESSION-20261117-STAGE-B",
  "target_date": "2026-11-17",
  "connection_state": "CONNECTED",
  "lifecycle_state": "ACTIVE_OBSERVATION",
  "last_tick_timestamp": "2026-11-17T10:24:12.418290+05:30",
  "tick_count": 1420,
  "received_bars": 24,
  "expected_bars": 75,
  "candle_counts_by_symbol": {
    "HDFCBANK": 12,
    "BHARTIARTL": 12
  },
  "uptime_seconds": 1845.2,
  "cpu_percent": 0.4,
  "memory_rss_mb": 42.15,
  "database_status": "COMMITTED_OK",
  "stalled_loop_detected": false,
  "stalled_seconds": 0.0,
  "authority": "OBSERVATION_ONLY",
  "live_broker_locked": true,
  "updated_at": "2026-11-17T10:24:12.418290+05:30"
}
```

---

### 3. FIELD DEFINITIONS & GOVERNANCE THRESHOLDS

```
========================================================================================================================
TELEMETRY FIELD SPECIFICATION & SURVEILLANCE RULES
========================================================================================================================
Field Key                 | Data Type     | Operational Purpose                    | Threshold / Alert Condition
------------------------------------------------------------------------------------------------------------------------
pid                       | Integer / null| Active scheduler operating OS PID.     | Alert if null during 09:15–15:30 IST.
session_id                | String        | Canonical session ID (STAGE-B).        | Must match SESSION-YYYYMMDD-STAGE-B.
connection_state          | Enum (String) | CONNECTED, RECONNECTING, DEGRADED,     | Alert if RECONNECTING > 60s;
                          |               | DISCONNECTED, STANDBY.                 | Alert CRITICAL if DEGRADED.
lifecycle_state           | Enum (String) | Authoritative 9-state machine state.   | Must align with exchange clock.
last_tick_timestamp       | ISO-8601      | Exact timestamp of most recent tick.   | Age must not exceed 30.0s.
tick_count                | Integer       | Monotonically increasing tick counter. | Must increment continuously.
received_bars             | Integer       | Total completed discrete 5-min bars.   | Target: 75 bars per symbol at close.
candle_counts_by_symbol   | Object (Map)  | Per-symbol completed bar counts.       | Parity required across symbols.
uptime_seconds            | Float         | Scheduler runtime process uptime.      | Track against session duration.
cpu_percent               | Float         | Instantaneous process CPU utilization. | Warning if > 50.0% sustained.
memory_rss_mb             | Float         | Resident Set Size memory (MB).         | Warning if > 500 MB (leak detection).
database_status           | Enum (String) | COMMITTED_OK, COMMITTED_SEALED, IDLE,  | Alert if WRITE_ERROR or LOCKED.
                          |               | WRITE_ERROR.                           |
stalled_loop_detected     | Boolean       | True if time since last tick > 60s.    | Trigger WARNING if True.
stalled_seconds           | Float         | Elapsed seconds since last heartbeat.  | Reset to 0.0 upon tick receipt.
authority                 | String        | OBSERVATION_ONLY (Inviolable).         | Fails closed if live orders requested.
live_broker_locked        | Boolean       | Physical broker lock status (True).    | Fatal violation if False.
========================================================================================================================
```

---

### 4. STALL DETECTION & LOOP HEARTBEAT MONITORING

The scheduler monitors loop responsiveness:
1. On each tick or cycle, `_last_tick_time` is recorded.
2. If `(now - _last_tick_time).total_seconds() > 60.0`, the loop is marked `stalled_loop_detected = True`.
3. An operational warning is dispatched to the notification sink and persisted to the telemetry file.
4. When incoming ticks resume, `stalled_loop_detected` returns to `False` and `stalled_seconds` resets to `0.0`.

---

### 5. CLI INSPECTION CAPABILITY

Operators can inspect real-time telemetry from the terminal at any time:

```bash
# Print current real-time telemetry snapshot
.venv/bin/python3 -m trading.observation.daily_scheduler --telemetry

# Print mid-session observation checkpoint
.venv/bin/python3 -m trading.observation.daily_scheduler --checkpoint
```

**Certified by:**  
*Principal Site Reliability Engineer & Monitoring Systems Specialist*  
*Timestamp: 2026-11-17T10:25:00+05:30*
