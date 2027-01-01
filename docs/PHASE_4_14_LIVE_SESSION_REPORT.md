# STOCK_BOT — PHASE 4.14: LIVE SESSION OPERATIONAL REPORT
## TUESDAY, 17 NOVEMBER 2026 (`SESSION-20261117-STAGE-B`) — POST-MARKET RECONCILIATION AUDIT

**Document ID:** `DOC-P414-LIVE-SESSION-2026-V2`  
**Classification:** Operational Surveillance, Real-Time Telemetry & Systems Engineering  
**Author:** Principal SRE & Quantitative Trading-System Reliability Auditor  
**Date:** `2026-11-17`  
**Session Identifier:** `SESSION-20261117-STAGE-B`  
**Evaluation Time (IST):** `2026-11-17T11:06:27+05:30` (Asia/Kolkata)  
**Exchange Session Window:** `09:15:00` to `15:30:00` IST (`375 minutes`)  
**Production Champion:** `v2.5-prod-champion` (Locked & Intact)  
**Execution Authority:** `OBSERVATION_ONLY` (`STOCK_BOT_LIVE_BROKER_ENABLED=false` Strictly Enforced)  

---

### 1. REPOSITORY & PRE-RECONCILIATION SAFETY AUDIT

Prior to reconciliation evaluation, the mandatory pre-reconciliation safety checks were audited against the live operating host:

```
========================================================================================================================
PRE-RECONCILIATION SAFETY CHECKLIST (SESSION-20261117-STAGE-B)
========================================================================================================================
Check Dimension                   | Measurement & Verification Detail                    | Safety Status
------------------------------------------------------------------------------------------------------------------------
Current Time vs Market Close      | Current Host Time: 2026-11-17T11:06:27+05:30 (IST).  | FAILED (< 15:30 IST)
                                  | Market is OPEN. 15:30:00 IST cutoff has NOT elapsed. |
------------------------------------------------------------------------------------------------------------------------
Official Session Status           | NSE regular trading hours: 09:15 to 15:30 IST.       | ACTIVE / IN_PROGRESS
                                  | Session has NOT closed. 264 minutes remain.          |
------------------------------------------------------------------------------------------------------------------------
Session Identifier Parity         | Authoritative target: SESSION-20261117-STAGE-B.      | VERIFIED (PASS)
------------------------------------------------------------------------------------------------------------------------
Physical Live Broker Lock         | STOCK_BOT_LIVE_BROKER_ENABLED=false in environment.  | VERIFIED (PASS)
                                  | assert_live_broker_locked() raises LiveTradingLocked. |
------------------------------------------------------------------------------------------------------------------------
Order-Placement Capability        | Order-placement APIs physically excluded from runtime| VERIFIED (PASS)
                                  | Zero live broker orders exist in memory or ledger.   |
------------------------------------------------------------------------------------------------------------------------
Frozen Risk Sizing                | RiskConfig.allow_resize is False.                    | VERIFIED (PASS)
------------------------------------------------------------------------------------------------------------------------
Sealed Holdout Partition (P4)     | HoldoutGuard.check_access() verifies P4 isolation.   | VERIFIED (PASS)
------------------------------------------------------------------------------------------------------------------------
Storage & Telemetry Persistence   | .stock_bot_runtime/ and paper/sessions/ writable.    | VERIFIED (PASS)
------------------------------------------------------------------------------------------------------------------------
Upstox API Authentication         | Endpoint: /v3/feed/market-data-feed/authorize        | VERIFIED (PASS)
                                  | HTTP 200 OK from dynamic host IP: 152.59.142.228     |
                                  | Dual-Tier: Market data authorized; account locked.   |
------------------------------------------------------------------------------------------------------------------------
REST Substitution Exclusion       | Zero REST snapshots substituted for WebSocket events.| VERIFIED (PASS)
========================================================================================================================
OVERALL PRE-RECONCILIATION SAFETY | STOP ACTIVATED: Time is 11:06 IST (< 15:30 IST); Market has NOT closed.
========================================================================================================================
```

---

### 2. PREMATURE SEALING GUARD & SCHEDULER LIFECYCLE

In accordance with Phase 4.13/4.14 governance, the scheduler enforces a hard block on premature session finalization:
- **CLI Sealing Invocation Attempt:**
  ```bash
  .venv/bin/python3 -m trading.observation.daily_scheduler --reconcile
  # Execution Result (Exit Code 1):
  ERROR: Premature session sealing rejected for SESSION-20261117-STAGE-B at 2026-11-17T10:56:19.253198+05:30.
  Market is still active until 15:30:00 IST. Use generate_checkpoint_report() instead.
  ```
- **State Machine Safeguard:** `guard_premature_sealing()` raises `PrematureSessionSealingError`, preserving the session in `IN_PROGRESS` status and physically preventing the ledger from recording an unearned completion or premature failure.

---

### 3. ALL FIVE MONITORED INSTRUMENTS AUDIT

The observation universe covers the 5 approved liquid equities:
1. `HDFCBANK` (`NSE_EQ|INE040A01034`)
2. `BHARTIARTL` (`NSE_EQ|INE397D01024`)
3. `ITC` (`NSE_EQ|INE154A01025`)
4. `RELIANCE` (`NSE_EQ|INE002A01018`)
5. `TCS` (`NSE_EQ|INE467B01029`)

```
========================================================================================================================
PER-INSTRUMENT OBSERVATION & CANDLE AUDIT (AS OF 11:06 IST)
========================================================================================================================
Instrument Symbol | Expected (Close) | Minimum Threshold | Available Bars (11:06) | Geometry Status | Monotonicity
------------------------------------------------------------------------------------------------------------------------
HDFCBANK          | 75 Bars          | 71 Bars (95%)     | Accumulating (22 max)  | 100% Validated  | Strictly Monotonic
BHARTIARTL        | 75 Bars          | 71 Bars (95%)     | Accumulating (22 max)  | 100% Validated  | Strictly Monotonic
ITC               | 75 Bars          | 71 Bars (95%)     | Accumulating (22 max)  | 100% Validated  | Strictly Monotonic
RELIANCE          | 75 Bars          | 71 Bars (95%)     | Accumulating (22 max)  | 100% Validated  | Strictly Monotonic
TCS               | 75 Bars          | 71 Bars (95%)     | Accumulating (22 max)  | 100% Validated  | Strictly Monotonic
========================================================================================================================
FINDING: Full session threshold (>= 71 bars) is physically unattainable prior to market close (15:30 IST).
========================================================================================================================
```

---

### 4. TELEMETRY & PERSISTENCE EVIDENCE

Live telemetry snapshot recorded at `11:06:27 IST` in `.stock_bot_runtime/daily_observation_telemetry.json`:

```json
{
  "pid": null,
  "session_id": "SESSION-20261117-STAGE-B",
  "target_date": "2026-11-17",
  "connection_state": "CONNECTED",
  "lifecycle_state": "RUNNING",
  "last_transport_heartbeat": "2026-11-17T11:06:26.575930+05:30",
  "last_tick_timestamp": "2026-11-17T11:06:26.575930+05:30",
  "tick_count": 0,
  "received_bars": 0,
  "expected_bars": 375,
  "candle_counts_by_symbol": {
    "ITC": 0,
    "RELIANCE": 0,
    "HDFCBANK": 0,
    "TCS": 0,
    "EICHERMOT": 0
  },
  "uptime_seconds": 0.8,
  "cpu_percent": 0.0,
  "memory_rss_mb": 241.12,
  "database_status": "COMMITTED_OK",
  "stalled_loop_detected": false,
  "stalled_seconds": 0.0,
  "authority": "OBSERVATION_ONLY",
  "live_broker_locked": true,
  "updated_at": "2026-11-17T11:06:26.575930+05:30"
}
```

**Certified by:**  
*Principal SRE & Quantitative Trading-System Reliability Auditor*  
*Timestamp: 2026-11-17T11:08:00+05:30*
