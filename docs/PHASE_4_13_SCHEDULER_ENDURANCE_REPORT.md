# STOCK_BOT — PHASE 4.13: SCHEDULER ENDURANCE REPORT
## FULL-SESSION PERSISTENCE, OBSERVATION CONTINUITY & STATE MACHINE ARCHITECTURE

**Document ID:** `DOC-P413-SCHEDULER-ENDURANCE-2026-V1`  
**Classification:** Systems Architecture, Reliability Engineering & Continuous Market Data Pipeline  
**Author:** Principal Site Reliability Engineer, Market Data Infrastructure Engineer & Systems Architect  
**Date:** `2026-11-17`  
**Target Environment:** Asia/Kolkata (IST, +05:30)  
**Production Champion:** `v2.5-prod-champion` (Locked & Intact)  
**Execution Authority:** `OBSERVATION_ONLY` (`STOCK_BOT_LIVE_BROKER_ENABLED=false` Strictly Enforced)  

---

### 1. ARCHITECTURAL OVERVIEW

The STOCK_BOT Daily Observation Scheduler (`DailyObservationScheduler`) orchestrates continuous, unattended prospective observation across the entire NSE cash trading session (09:15:00 to 15:30:00 IST). 

Phase 4.13 hardens the scheduler against transient disconnections, premature finalization, process collisions, and pipeline stalls.

```mermaid
stateDiagram-v2
    [*] --> PRE_MARKET: 08:45 IST Preflight Audit
    PRE_MARKET --> BLOCKED: Preflight Failure (e.g. DNS / UDAPI1221)
    PRE_MARKET --> ACTIVE_OBSERVATION: 09:15 IST Market Open
    BLOCKED --> PRE_MARKET: Network Recovery / Operator Action
    ACTIVE_OBSERVATION --> RECONNECTING: WebSocket Drop / Transport Error
    RECONNECTING --> ACTIVE_OBSERVATION: Exponential Backoff Reconnect & Subscription Resubmitted
    RECONNECTING --> DEGRADED: Max Retries Exceeded / Outage
    DEGRADED --> ACTIVE_OBSERVATION: Reconnection Succeeded
    ACTIVE_OBSERVATION --> POST_MARKET_RECONCILIATION: 15:30 IST Market Close Reached
    POST_MARKET_RECONCILIATION --> VALID: All 7 Gates Pass (>= 95% Bars & Uptime)
    POST_MARKET_RECONCILIATION --> INCOMPLETE: Missing Candles (< 95%)
    POST_MARKET_RECONCILIATION --> INVALID: Data Corruption / Geometric Failure
    POST_MARKET_RECONCILIATION --> BLOCKED: Broker Lock Violated
```

---

### 2. CORE SUBSYSTEM IMPLEMENTATIONS

#### A. Process Singleton & Lock Management
- **Advisory File Lock (`fcntl.flock`):** Exclusive non-blocking lock (`LOCK_EX | LOCK_NB`) acquired on `.stock_bot_runtime/daily_observation_scheduler.lock`.
- **PID File Tracking:** Current PID and ISO timestamp written to `.stock_bot_runtime/daily_observation_scheduler.pid`.
- **Duplicate Prevention:** A second scheduler instance fails immediately with `SchedulerProcessLockedError`, preventing split-brain execution or dual observation records.
- **Clean Signal Handling:** `SIGINT` and `SIGTERM` handlers ensure graceful loop exit, lock release, and status persistence (`STOPPED`).

#### B. Market-Window Lifecycle Management
- **Pre-Market Armed Phase (`08:45–09:15 IST`):** Validates exchange calendar, system clock alignment, runtime storage accessibility, and Upstox Market Data Feed V3 authorization.
- **Active Observation Window (`09:15–15:30 IST`):** Exactly 375 minutes (22,500 seconds) duration. Loops over configured universe (`HDFCBANK`, `BHARTIARTL`, `ITC`, `RELIANCE`, `TCS`).
- **Post-Market Reconciliation Window (`15:30–16:00 IST`):** Only after the 15:30:00 IST cutoff can final session sealing and 7-gate reconciliation execute.

#### C. WebSocket Reconnection & Exponential Backoff
When a network glitch or transport reset occurs:
1. Transition state from `ACTIVE_OBSERVATION` to `RECONNECTING`.
2. Execute backoff delays: `[1.0s, 2.0s, 4.0s, 8.0s, 16.0s, 30.0s]`.
3. Re-establish WebSocket connection to `wss://wsfeeder-api.upstox.com/market-data-feeder/v3/upstox-developer-api/feeds`.
4. Resubmit full subscription manifests for all monitored instruments.
5. On successful acknowledgment, transition back to `ACTIVE_OBSERVATION`.

#### D. 5-Minute Half-Open Candle Geometry `[T_start, T_end)`
- **Standardized Intervals:** Exactly 75 5-minute bars per instrument per full trading day:
  - Bar 01: `09:15:00` to `09:20:00` IST
  - Bar 02: `09:20:00` to `09:25:00` IST
  - ...
  - Bar 75: `15:25:00` to `15:30:00` IST
- **Open Bar Protection:** Open, actively forming candles are never treated as finalized or submitted for candidate decisioning until the interval window closes.
- **Event Deduplication:** Duplicate incoming ticks with matching `(symbol, timestamp, ltp, volume)` are suppressed.
- **Strict REST Exclusion:** REST quote snapshots cannot substitute for missing WebSocket feed events. WebSocket events are tagged `LIVE_UPSTOX_V3_STREAM`.

#### E. Premature Sealing Guard
- If `reconcile_and_seal_session()` is invoked while `now.time() < 15:30:00 IST` on the session trading day:
  - The call is rejected with `PrematureSessionSealingError`.
  - Final sealing is blocked.
  - Callers requesting mid-session visibility are routed to `generate_checkpoint_report()`, which returns `"report_type": "CHECKPOINT"`, `"session_status": "IN_PROGRESS"`.

---

### 3. RELIABILITY MATRIX & RECOVERY CAPABILITIES

```
========================================================================================================================
SCHEDULER RELIABILITY & FAILURE RECOVERY MATRIX
========================================================================================================================
Failure Scenario                  | Detection Mechanism          | Recovery Action                      | Verification
------------------------------------------------------------------------------------------------------------------------
Mid-Session Sealing Attempt       | guard_premature_sealing()    | Raises PrematureSessionSealingError  | PASS (Tested)
                                  |                              | Returns CHECKPOINT report only       |
------------------------------------------------------------------------------------------------------------------------
Transient WebSocket Disconnect    | FeedContinuityTracker        | Reconnect with backoff [1s..30s]     | PASS (Tested)
                                  | Heartbeat monitor            | Automatic subscription restoration   |
------------------------------------------------------------------------------------------------------------------------
Preflight DNS Failure             | Socket exception capture     | Fail-closed to BLOCKED; retry on tick| PASS (Tested)
------------------------------------------------------------------------------------------------------------------------
Process Collision / Double Launch | fcntl.flock exclusive lock   | Second process rejected immediately  | PASS (Tested)
------------------------------------------------------------------------------------------------------------------------
Scheduler Crash / Host Restart    | scheduler_state.json load    | Restores state; resumes observation  | PASS (Tested)
------------------------------------------------------------------------------------------------------------------------
Observation Loop Stall (> 60s)    | _stall_threshold_seconds     | Flags stalled_loop_detected=True     | PASS (Tested)
------------------------------------------------------------------------------------------------------------------------
Duplicate Reconciliation Call     | SessionEvidenceLedger audit  | Idempotent return; 0 ledger clones   | PASS (Tested)
========================================================================================================================
```

**Certified by:**  
*Principal Site Reliability Engineer, Market Data Infrastructure Engineer & Systems Architect*  
*Timestamp: 2026-11-17T10:25:00+05:30*
