# STOCK_BOT — PHASE 4.13: CONTROLLED ENDURANCE TEST REPORT
## FULL-DURATION SYNTHETIC FIXTURE ENDURANCE SIMULATION (375-MINUTE SESSION)

**Document ID:** `DOC-P413-ENDURANCE-TEST-2026-V1`  
**Classification:** Chaos Engineering, Full-Session Endurance Simulation & Performance Validation  
**Author:** Principal SRE & Quantitative Trading-System Reliability Engineer  
**Date:** `2026-11-17`  
**Test Module:** `tests/trading/test_phase4_13_controlled_endurance_simulation.py`  
**Environment:** Isolated Sandbox (`tmp_path`, Zero Production Ledger Contamination)  
**Production Champion:** `v2.5-prod-champion` (Locked & Intact)  
**Execution Authority:** `OBSERVATION_ONLY` (`STOCK_BOT_LIVE_BROKER_ENABLED=false` Strictly Enforced)  

---

### 1. SIMULATION PROTOCOL & ISOLATION ASSURANCE

To empirically validate the scheduler across the entire 375-minute trading day (09:15:00 to 15:30:00 IST) without corrupting genuine prospective ledgers or relying on wall-clock wait times, a high-fidelity time-stepped simulation was executed:
- **Time Controller:** `SimulatedClock` stepping through all 75 5-minute half-open intervals `[T_start, T_end)`.
- **Environment Isolation:** Dedicated temporary directories for state, lock, PID, telemetry, and append-only ledgers. Zero interaction with production `paper/sessions/session_evidence_ledger.jsonl`.
- **Fault Injections:** Mid-session transport reset, quiet instrument intervals, checkpoint queries, and unauthorized premature sealing attempts.

---

### 2. CHRONOLOGICAL STEP-BY-STEP SIMULATION LOG

```
========================================================================================================================
FULL-DURATION 375-MINUTE CONTROLLED ENDURANCE TIMELINE
========================================================================================================================
Step | Simulated Time (IST) | Subsystem Action & Fault Injection              | Observed Response & Verification
------------------------------------------------------------------------------------------------------------------------
01   | 08:45:00             | Pre-Market Preflight Execution                  | Upstox market data authorized (200 OK).
     |                      |                                                 | Session registered as PRE_MARKET.
------------------------------------------------------------------------------------------------------------------------
02   | 09:15:00             | Market Open Transition                          | Session transitioned to ACTIVE_OBSERVATION.
     |                      |                                                 | Universe subscriptions armed (HDFCBANK, BHARTIARTL).
------------------------------------------------------------------------------------------------------------------------
03   | 09:15:00–11:20:00    | Intervals 00 through 24 Aggregation             | 25 consecutive 5-minute bars aggregated per symbol.
     |                      | (Bars 01 to 25 formed)                          | Monotonic timestamps, OHLCV geometric consistency.
------------------------------------------------------------------------------------------------------------------------
04   | 11:20:00 (Int 25)    | INJECTED FAULT: Simulated WebSocket Drop        | Session transitioned to RECONNECTING.
     |                      | TCP socket reset injected mid-interval.         | Exponential backoff [0.001s, 0.002s] executed.
     |                      |                                                 | Universe subscriptions restored cleanly.
     |                      |                                                 | Session transitioned back to ACTIVE_OBSERVATION.
------------------------------------------------------------------------------------------------------------------------
05   | 12:10:00 (Int 35)    | INJECTED FAULT: Quiet Symbol (BHARTIARTL)       | HDFCBANK received ticks; BHARTIARTL received 0 ticks.
     |                      | Illiquidity simulation (no trades for 5m).      | Transport heartbeat pulsed continuously.
     |                      |                                                 | stalled_loop_detected remained FALSE (No False Alert).
     |                      |                                                 | symbol_freshness flagged BHARTIARTL as QUIET.
------------------------------------------------------------------------------------------------------------------------
06   | 12:35:00 (Int 40)    | OPERATOR ACTION: Mid-Session Checkpoint Request | generate_checkpoint_report() returned status IN_PROGRESS.
     |                      | Operator requests progress inspection.          | final_sealing_permitted returned FALSE.
     |                      |                                                 | Active session preserved; zero ledger writes.
------------------------------------------------------------------------------------------------------------------------
07   | 13:25:00 (Int 50)    | INJECTED FAULT: Premature Sealing Attempt       | Call to reconcile_and_seal_session() rejected!
     |                      | Unauthorized mid-session sealing attempt.       | Raised PrematureSessionSealingError.
     |                      |                                                 | Finalization blocked; session remains ACTIVE.
------------------------------------------------------------------------------------------------------------------------
08   | 13:30:00–15:25:00    | Intervals 51 through 74 Aggregation             | Final bars formed up to Interval 74.
     |                      | (Bars 51 to 75 formed)                          | Total completed bars: 75 HDFCBANK, 75 BHARTIARTL.
------------------------------------------------------------------------------------------------------------------------
09   | 15:30:00             | Market Close Cutoff                             | Final 5-minute candle interval closed [15:25, 15:30).
     |                      | Regular NSE cash market closed.                 | Active observation loop completed.
------------------------------------------------------------------------------------------------------------------------
10   | 15:35:00             | Post-Market Reconciliation & Final Sealing      | reconcile_and_seal_session() permitted post-15:30.
     |                      | All seven reconciliation gates executed.        | All 7 gates passed (100% bars, 100% feed uptime).
     |                      |                                                 | Session sealed as VALID. 1 record appended to ledger.
------------------------------------------------------------------------------------------------------------------------
11   | 15:40:00             | Idempotent Re-Sealing Verification              | reconcile_and_seal_session() invoked second time.
     |                      | Repeated post-market call.                      | Returned existing record; exactly 1 ledger record kept.
========================================================================================================================
```

---

### 3. EXCHANGE CANDLE CONTRACT & BOUNDARY VERIFICATION

Empirical results from `test_candle_contract_boundaries_and_anomalies`:

```
========================================================================================================================
CANDLE BOUNDARY & ANOMALY INJECTION RESULTS
========================================================================================================================
Boundary / Condition Injected           | Expected Reaction                     | Observed Result                 | Status
------------------------------------------------------------------------------------------------------------------------
Tick at 09:14:59 IST (Pre-Market)       | Reject tick as OUTSIDE_SESSION        | validate_and_ingest() -> False  | PASS
Tick at 09:15:00 IST (First Bar Start)  | Accept tick as valid Bar 1            | validate_and_ingest() -> True   | PASS
Duplicate Tick (Identical OHLCV & Time) | Reject tick as DUPLICATE_CANDLE       | validate_and_ingest() -> False  | PASS
Conflicting Tick (Diff OHLCV, Same Time)| Reject tick as CONFLICTING_CANDLE     | validate_and_ingest() -> False  | PASS
Out-of-Order Tick (09:10 after 09:15)   | Reject tick as OUT_OF_ORDER           | validate_and_ingest() -> False  | PASS
Tick at 15:25:00 IST (Last Bar Start)   | Accept tick as valid Bar 75           | validate_and_ingest() -> True   | PASS
Tick at 15:30:01 IST (Post-Market)      | Reject tick as OUTSIDE_SESSION        | validate_and_ingest() -> False  | PASS
========================================================================================================================
```

---

### 4. COMMAND LINE EXECUTION & VERIFICATION

```bash
# Command:
.venv/bin/pytest tests/trading/test_phase4_13_controlled_endurance_simulation.py -v

# Output:
============================= test session starts ==============================
platform linux -- Python 3.14.4, pytest-9.1.1, pluggy-1.6.0 -- /home/vishal-rajbans/STOCK_MODEL/Stock_Bot/.venv/bin/python
cachedir: .pytest_cache
rootdir: /home/vishal-rajbans/STOCK_MODEL/Stock_Bot
configfile: pytest.ini
plugins: anyio-4.15.1, typeguard-4.4.4
collecting ... collecting 2 items                                                             collected 2 items                                                              

tests/trading/test_phase4_13_controlled_endurance_simulation.py::test_full_duration_controlled_endurance_session_375min PASSED [ 50%]
tests/trading/test_phase4_13_controlled_endurance_simulation.py::test_candle_contract_boundaries_and_anomalies PASSED [100%]

============================== 2 passed in 1.64s ===============================
```

**Certified by:**  
*Principal SRE & Quantitative Trading-System Reliability Engineer*  
*Timestamp: 2026-11-17T10:40:00+05:30*
