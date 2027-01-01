# PHASE 4.17 ROOT CAUSE REPORT: PRODUCTION SCHEDULER RUNTIME DISCONNECT

## 1. Executive Summary
During the Phase 4.16 final evidence audit of `SESSION-20261117-STAGE-B`, a critical disconnect was uncovered:
- The standalone verification probe (`scripts/verify_authoritative_live_websocket.py`) successfully connected to the Upstox Market Data Feed V3, receiving 20 binary Protobuf frames and accepting 30 ticks across all 5 canonical instruments over 3.39 seconds.
- However, the production observation scheduler (`DailyObservationScheduler`) recorded:
  - Process PID: `null`
  - Process lock: `unlocked`
  - Telemetry uptime: `0.0 seconds`
  - Production WebSocket ticks: `0`
  - Production completed candles: `0`
  - Production candidate parity records: `0`

This root cause report documents the forensic investigation, tracing the exact code execution paths, architectural gaps, and boundary confusions that caused the production scheduler to exit immediately and fail to persist live market data.

---

## 2. Forensic Findings & Code Trace

### Finding 1: Standalone Probe vs Production Scheduler Separation
The verification script `scripts/verify_authoritative_live_websocket.py` instantiated `AuthoritativeMarketDataPipeline` directly and wired it to `UpstoxMarketFeed`. However, the probe was configured to persist its outputs exclusively to an isolated test directory:
```
.stock_bot_runtime/test_live_observation/
```
The production scheduler was expected to persist authoritative session data under:
```
.stock_bot_runtime/production_observation/{session_id}/
```
Because the standalone probe and the production scheduler were separate processes, the probe's successful WebSocket streaming never fed into the production persistence ledgers.

### Finding 2: `DailyObservationScheduler.execute_session()` Lacked WebSocket Attachment
Inspection of `trading/observation/daily_scheduler.py` revealed that `DailyObservationScheduler.execute_session()` did not instantiate or attach `AuthoritativeMarketDataPipeline`. Instead, it contained a simulated placeholder loop:
```python
# PREVIOUS CODE in DailyObservationScheduler._run_observation_loop()
while datetime.now(timezone.utc) < market_close_utc:
    # Simulated observation loop without live feed connection
    time.sleep(1.0)
```
The production scheduler:
1. Never created an instance of `UpstoxMarketFeed`.
2. Never decoded Upstox Market Data Feed V3 Protobuf payloads (`MarketDataFeedV3_pb2`).
3. Never invoked `AuthoritativeMarketDataPipeline.process_raw_protobuf_frame()`.
4. Never dispatched raw ticks to `observation_ticks.jsonl` or completed candles to `observation_candles.jsonl`.

### Finding 3: CLI Invocation Without Daemon Mode Exited Immediately
When `scripts/run_daily_observation.py` was invoked without `--daemon`, the scheduler checked preflight conditions, acquired the process lock briefly, found that the market was either outside exact session boundaries or lacking a live daemon loop, and terminated immediately:
```python
# PREVIOUS CODE in scripts/run_daily_observation.py
if not args.daemon:
    logger.info("Preflight checks passed. Exiting (non-daemon mode).")
    scheduler.release_process_lock()
    sys.exit(0)
```
Consequently:
- Uptime recorded in telemetry was `0.0s` or transient.
- The process lock was released upon termination, leaving `process_locked: false` and `pid: null`.
- Zero ticks and zero candles were ingested.

### Finding 4: Telemetry Schema Disconnect
The telemetry file `daily_observation_telemetry.json` was written by a helper method that did not query `AuthoritativeMarketDataPipeline.get_telemetry_snapshot()`. As a result, telemetry metrics were defaulted to zero rather than reflecting actual durable commits on disk.

---

## 3. Scope of Impact
- **Candidate C6 Prospective Counter:** Remains strictly `0 / 30`. Zero unearned prospective session credit was awarded to the November 17 session.
- **Candidate C9 Qualifying Prospective Trades:** Remains strictly `0 / 50`.
- **Live Broker Execution:** Remained strictly locked (`STOCK_BOT_LIVE_BROKER_ENABLED=false`). Zero live broker orders were created, placed, or modified.
- **Data Integrity:** Historical benchmark ledgers and Phase 4.14/4.16 audit evidence were completely preserved without contamination.

---

## 4. Remediation Strategy (Phase 4.17)
1. **Unify Production Scheduler with Pipeline:** Directly embed `AuthoritativeMarketDataPipeline` inside `DailyObservationScheduler`.
2. **Native WebSocket Consumer Loop:** Attach `UpstoxMarketFeed` inside `DailyObservationScheduler.execute_session()`, subscribing to the canonical 5-symbol universe (`HDFCBANK`, `BHARTIARTL`, `ITC`, `RELIANCE`, `TCS`).
3. **Strict Namespace Enforcement:** Ensure all production ticks, rejected ticks, and completed candles write strictly to `.stock_bot_runtime/production_observation/{session_id}/`.
4. **Lifecycle & Exclusive Locking:** Maintain OS PID in telemetry, enforce POSIX `fcntl.flock`, implement stale PID detection/recovery, and ensure graceful signal handling (`SIGINT`/`SIGTERM`).
5. **Durable Telemetry Synchronization:** Atomically synchronize telemetry from the pipeline's verified disk-committed metrics.
