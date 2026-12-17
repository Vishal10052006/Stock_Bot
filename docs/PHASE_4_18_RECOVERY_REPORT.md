# PHASE 4.18 RECOVERY REPORT: RESTART RECOVERY & FAULT-TOLERANCE AUDIT

## 1. Executive Summary
In quantitative trading operations, host reboots, container lifecycle events, and network disconnects must not cause data corruption, double-counting, or ledger inconsistencies.

This report documents the verification of the restart recovery and process resilience mechanisms of the `DailyObservationScheduler` and `AuthoritativeMarketDataPipeline`, tested in an isolated test environment and validated during live runtime.

---

## 2. Recovery Architecture & State Restoration

When `AuthoritativeMarketDataPipeline` is instantiated for an existing session ID:
```
.stock_bot_runtime/production_observation/{session_id}/
├── observation_ticks.jsonl
├── observation_candles.jsonl
└── rejected_ticks.jsonl
```
The pipeline automatically invokes `_recover_existing_state()`:

1. **Tick Ledger Recovery:**
   - Reads `observation_ticks.jsonl`.
   - Populates `_seen_ticks` set with `(symbol, timestamp_ms, price, volume)` tuples.
   - Populates `_seen_hashes` set with SHA-256 payload hashes.
   - Restores `_accepted_tick_count` exactly to the number of durable committed records on disk.
   - Restores `_symbol_last_timestamp_ms` per symbol to enforce monotonicity on subsequent ticks.

2. **Candle Ledger Recovery:**
   - Reads `observation_candles.jsonl`.
   - Restores `_completed_candles_by_symbol[symbol]` per instrument.
   - Restores `total_completed_candles`.

3. **Rejection Ledger Preservation:**
   - Appends subsequent duplicate or malformed events without overwriting prior records.

---

## 3. Deduplication Verification Across Process Restarts

To verify idempotency across restarts, an isolated test was executed:
- **Test ID:** `TestPhase418ContinuousObservationValidation::test_restart_recovery_in_isolated_environment`
- **Procedure:**
  1. Instantiated Pipeline 1 in an isolated temporary directory.
  2. Ingested and persisted `TICK-001` (`HDFCBANK`, price: 820.50, volume: 500, hash: `hash101`).
  3. Verified `accepted_tick_count == 1`.
  4. Terminated Pipeline 1.
  5. Instantiated Pipeline 2 pointing to the exact same storage directory.
  6. Verified `accepted_tick_count == 1` restored from disk.
  7. Attempted to re-ingest the exact same tick.
  8. Verified duplicate signature was detected.
  9. Verified duplicate tick was rejected and logged to `rejected_ticks.jsonl` with `reason_code: "REJECTED_DUPLICATE"`.
  10. Verified `observation_ticks.jsonl` remained strictly at 1 record (zero duplicate insertion).
- **Result:** **PASS**.

---

## 4. Stale PID & Process Lock Recovery

1. **Flock Mutual Exclusion:**
   - Locking is governed by POSIX `fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)` on `.stock_bot_runtime/daily_scheduler.lock`.
   - If an active process holds the flock, secondary launches fail immediately with `BlockingIOError`.

2. **Stale Lock Detection:**
   - If a previous process was killed abruptly (e.g. `kill -9` or system power cut), the lock file may contain an obsolete PID.
   - `acquire_process_lock()` probes the recorded PID using `os.kill(old_pid, 0)`:
     - If `ProcessLookupError` (ESRCH) is raised, the operating system confirms no process with that PID exists.
     - The scheduler logs the stale lock cleanup, resets the file descriptor, and successfully acquires the lock.
     - If the PID exists, acquisition is rejected to prevent duplicate execution.

---

## 5. Production Session Non-Interference Invariant
- During `SESSION-20261118-STAGE-B`, the live production scheduler process (`PID: 25937`) was run continuously without intentional kills or artificial restarts.
- Clean shutdown was initiated only upon reaching the configured test duration limit, cleanly flushing buffers, releasing flock, and logging `STOPPED` status.
