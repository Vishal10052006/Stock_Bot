# PHASE 4.17 PROCESS LIFECYCLE REPORT: SCHEDULER SUPERVISION & RESILIENCE

## 1. Process Supervision Architecture
The `DailyObservationScheduler` is supervised as a high-reliability Linux process designed to operate continuously across market hours (09:15 to 15:30 IST) without silent exits, resource leaks, or duplicate instances.

---

## 2. Exclusive Locking & Concurrency Control
- **Mechanism:** Linux POSIX `fcntl.flock(self._lock_file, fcntl.LOCK_EX | fcntl.LOCK_NB)`.
- **Lock File:** `.stock_bot_runtime/daily_scheduler.lock`.
- **Concurrency Invariant:** Exactly one observation scheduler process may run at any time.
- **Mutual Exclusion Verification:** When a secondary process attempts to invoke `acquire_process_lock()`, the non-blocking flock immediately fails with `BlockingIOError`, and the second scheduler halts execution safely without corrupting the running process.

---

## 3. Stale PID Detection & Recovery
If an operating system crash, container kill, or unhandled SIGKILL terminates the process abruptly without releasing the flock, the lock file may retain a stale PID.
- `DailyObservationScheduler.acquire_process_lock()` inspects the recorded PID in the lock file.
- It executes `os.kill(old_pid, 0)`:
  - If `ProcessLookupError` (ESRCH) is raised, the operating system confirms that no process with that PID exists.
  - The stale lock is logged, the file descriptor is reset, and the new scheduler process cleanly acquires the exclusive lock.
  - If the process is alive (no error), the lock acquisition is aborted to prevent concurrent execution.

---

## 4. Signal Handling & Clean Shutdown
To ensure data integrity and prevent hanging file descriptors, `DailyObservationScheduler` registers custom POSIX signal handlers for:
- `SIGINT` (Terminal interrupt / Ctrl+C)
- `SIGTERM` (Supervisory termination from systemd or container orchestrators)

Upon signal receipt:
1. Sets `_shutdown_requested = True` and transitions lifecycle state to `TERMINATING`.
2. Flushes all pending tick buffers to `observation_ticks.jsonl` and `rejected_ticks.jsonl`.
3. Completes and persists any open 5-minute candles to `observation_candles.jsonl`.
4. Closes the WebSocket connection gracefully.
5. Updates `daily_observation_telemetry.json` and records final status in `daily_scheduler_status.json` (`lifecycle_state: STOPPED` or `TERMINATED`).
6. Releases the POSIX flock and closes the lock file.
7. Exits cleanly with status code 0.

---

## 5. Transport Heartbeats & Quiet Instrument Decoupling
To eliminate false-positive "stalled loop" alerts during quiet trading periods:
- **Transport Heartbeat:** Updates every time a WebSocket ping/pong frame or transport message is processed.
- **Instrument Tick Timestamp:** Tracks per-symbol market activity.
- The stalled-loop detection watchdog verifies `(current_time - last_transport_heartbeat) > stall_threshold_seconds`. A symbol with zero trades over a 1-minute period does not trigger a stall alert as long as the WebSocket transport remains active.
