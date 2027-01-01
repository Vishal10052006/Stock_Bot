# STOCK_BOT — BLOCK 5 SESSION OPERATIONAL REPORT: 2026-11-22

**Observation Phase:** Phase 5.2.49 Frozen Prospective Observation Continuation  
**Calendar Date:** Sunday, 2026-11-22 (Non-Trading Weekend Interlude)  
**Active Block:** Block 5 (Prospective Holding Period: Calendar Day 4 of 8)  
**Operational Status:** `INITIALIZED_AWAITING_HOLDING_PERIOD` (`can_settle=false`)  
**Daemon Supervisor State:** Running (PID recorded in runtime status; awaiting Session 3 open)  
**Next Session:** `SESSION-20261123-STAGE-B` (Monday, 2026-11-23 at 09:15:00 IST)  

---

## 1. EXECUTIVE SUMMARY & WEEKEND MARKET STATUS

On Sunday, November 22, 2026, the National Stock Exchange of India (NSE) cash equity segment is officially closed for the weekend. In strict accordance with the quantitative observation protocol:

- **Intraday Bar Quota for 2026-11-22:** Exactly 0 bars scheduled or expected. Zero synthetic, interpolated, or artificial candles were recorded.
- **Elapsed Sessions:** 2 regular NSE trading sessions have successfully elapsed:
  1. *Session 1:* Thursday, 2026-11-19 (09:15–15:30 IST) — Modeled entry at 09:15:00 IST open.
  2. *Session 2:* Friday, 2026-11-20 (09:15–15:30 IST) — Regular intraday observation.
- **Pending Regular Sessions:** 3 regular NSE trading sessions remain:
  3. *Session 3:* Monday, 2026-11-23 (09:15–15:30 IST).
  4. *Session 4:* Wednesday, 2026-11-25 (09:15–15:30 IST).
  5. *Session 5:* Thursday, 2026-11-26 (09:15–15:30 IST) — Modeled exit reference at 15:30:00 IST close.
- **Official Holiday Exclusion:** Tuesday, November 24, 2026 is an official NSE trading holiday (**Gurunanak Jayanti**). No session will be scheduled or executed on this day.

---

## 2. DAEMON STATE & PROCESS SUPERVISOR AUDIT

The operational supervisor daemon state has been audited from runtime persistence files:

| Attribute | Persisted Runtime Value | Authoritative Verification |
|---|---|---|
| **Scheduler State File** | `.stock_bot_runtime/daily_observation_status.json` | Valid JSON, updated by supervisor |
| **Active Block ID** | `5` | Matches Block 5 evaluation |
| **Scheduler Lifecycle State** | `SCHEDULED` / `INITIALIZED_AWAITING_HOLDING_PERIOD` | Awaiting next market open |
| **Holding Horizon Elapsed** | `false` | 2/5 sessions completed |
| **Total Settled Blocks** | `4` (Blocks 1–4 immutable) | Verified against historical ledgers |
| **Active Process Lock** | `.stock_bot_runtime/daily_observation_scheduler.lock` | Advisory `flock` active |
| **Next Target Date** | `2026-11-23` | Monday regular trading day |
| **Next Session ID** | `SESSION-20261123-STAGE-B` | Causal identifier verified |
| **Next Scheduled Trigger** | `2026-11-23T09:15:00+05:30` | NSE Market Open |

---

## 3. EXTENDED 11-INSTRUMENT UNIVERSE SUBSCRIPTION READINESS

The observation ingestion pipeline (`AuthoritativeMarketDataPipeline`) and daily scheduler (`DailyObservationScheduler`) dynamically support the full 11-instrument universe:

| # | Symbol | Exchange Key | Instrument Type | Intraday Bars/Session | Expected Bars/Session |
|---|---|---|---|---|---|
| 1 | `AXISBANK` | `NSE_EQ|INE238A01034` | Equity | 75 | 75 |
| 2 | `BHARTIARTL` | `NSE_EQ|INE397D01024` | Equity | 75 | 75 |
| 3 | `HDFCBANK` | `NSE_EQ|INE040A01034` | Equity | 75 | 75 |
| 4 | `ICICIBANK` | `NSE_EQ|INE090A01021` | Equity | 75 | 75 |
| 5 | `INFY` | `NSE_EQ|INE009A01021` | Equity | 75 | 75 |
| 6 | `ITC` | `NSE_EQ|INE154A01025` | Equity | 75 | 75 |
| 7 | `LT` | `NSE_EQ|INE018A01030` | Equity | 75 | 75 |
| 8 | `RELIANCE` | `NSE_EQ|INE002A01018` | Equity | 75 | 75 |
| 9 | `SBIN` | `NSE_EQ|INE062A01020` | Equity | 75 | 75 |
| 10 | `TCS` | `NSE_EQ|INE467B01029` | Equity | 75 | 75 |
| 11 | `NIFTY 50` | `NSE_INDEX|Nifty 50` | Index Benchmark | 75 | 75 |
| **Total** | **11 Instruments** | — | — | — | **825 bars/session** |

### Accounting Breakdown:
- **Pilot Equities Only (5 Symbols):** 375 bars/session ($5 	imes 75$).
- **Full Equities Universe (10 Symbols):** 750 bars/session ($10 	imes 75$).
- **Complete Evaluated Universe (11 Instruments):** 825 bars/session ($11 	imes 75$).
- **5-Session Block 5 Total Quota:** 4,125 completed 5-minute bars.

---

## 4. FAIL-CLOSED RECOVERY & SYSTEM RESILIENCE

The production architecture enforces five automated reliability and resilience mechanisms:

1. **Stale PID Lockfile Recovery:**  
   The scheduler inspects `.stock_bot_runtime/daily_observation_scheduler.lock` using advisory `flock` and process liveness probes (`os.kill(pid, 0)`). If a prior daemon terminated unexpectedly, stale locks are cleanly detached without operator intervention, preventing deadlocks while strictly blocking concurrent duplicate daemons.
2. **Decoupled Transport Pulse vs Quiet Symbols:**  
   Stall detection evaluates transport WebSocket heartbeat frames rather than individual instrument ticks. Low-liquidity or non-trading weekend periods never trigger spurious transport reconnect storms.
3. **Monotonic Deduplication:**  
   The pipeline indexes all incoming ticks with compound keys `(symbol, timestamp_nano, sequence_id)` and rejects duplicates and backward-stepping timestamps with zero data corruption.
4. **Physical Broker Lockout:**  
   `STOCK_BOT_LIVE_BROKER_ENABLED=false` is enforced at the root configuration and execution engine levels. Any execution path attempting to route live orders raises `RuntimeError` fail-closed.
5. **Data Quality & Schema Gates:**  
   Inbound frames must conform to Upstox Market Data Feed V3 Protobuf schemas. Malformed or partial frames increment rejected counters and are logged to operational incident registers.

---

## 5. BLOCK 5 SETTLEMENT GATE AUDIT

Evaluation via `BlockSettlementGate.evaluate_settlement_readiness()` at current timestamp `2026-11-22T21:48:00+05:30`:

```json
{
  "block_id": 5,
  "can_settle": false,
  "evaluated_at": "2026-11-22T21:48:00+05:30",
  "blockers": [
    "CLOCK_GATE: Current time 2026-11-22 21:48:00+05:30 is before maturity 2026-11-26 15:30:00+05:30",
    "SESSION_GATE: Block 5 has completed 2/5 sessions; minimum 5 sessions required",
    "COVERAGE_GATE: Block 5 data coverage is incomplete (in-progress prospective observation)"
  ],
  "gates_passed": [
    "PREDICTION_LEDGER_HASH_GATE (384862c8b31c...)",
    "FROZEN_MODEL_HASH_GATE (5/5 canonical models)",
    "PHYSICAL_BROKER_LOCK_GATE (STOCK_BOT_LIVE_BROKER_ENABLED=false)"
  ]
}
```

### Settlement Verdict
**`can_settle = false` — HARD-LOCKED.** Block 5 remains strictly non-settled. Final settlement is scheduled to execute only after Session 5 closes on Thursday, November 26, 2026 at 15:30:00 IST.
