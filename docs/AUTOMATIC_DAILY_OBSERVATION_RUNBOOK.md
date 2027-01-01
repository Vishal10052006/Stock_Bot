# STOCK_BOT — AUTOMATIC DAILY OBSERVATION SCHEDULER RUNBOOK

**Document Version:** 1.0.0 — Production-Grade Autonomous Observation  
**Date:** Tuesday, November 3, 2026  
**Timezone:** `Asia/Kolkata` (IST, UTC+05:30)  
**Author:** Quantitative Trading Systems Infrastructure Engineer  
**Repository:** `~/STOCK_MODEL/Stock_Bot`  
**Execution Authority:** `OBSERVATION_ONLY` (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)

---

## 1. Architectural Overview

The **Automatic Daily Observation Scheduler** (`DailyObservationScheduler`) automates the continuous recording and evaluation of genuine NSE market observation sessions without manual operator triggering every morning.

```
+-----------------------------------------------------------------------------------------+
|                                  NSE TRADING CALENDAR                                   |
|                        Asia/Kolkata (IST) · 09:15–15:30 IST                             |
|          Automatic Weekend Skipping (Sat/Sun) · Official 2026 Holidays Gating           |
+-----------------------------------------------------------------------------------------+
                                             |
                                             v
+-----------------------------------------------------------------------------------------+
|                           8-POINT PREFLIGHT AUDIT ENGINE                                |
| 1. Live Broker Lock (Locked)               5. System Clock & TZ (Asia/Kolkata)          |
| 2. Sizing Frozen (allow_resize=False)      6. Storage Writable (Runtime/Ledger)         |
| 3. Sealed Holdout (P4 Sealed)              7. Universe Verified (5 NSE Symbols)         |
| 4. Calendar Check (Trading Day True)       8. Upstox API & Static-IP Check              |
+-----------------------------------------------------------------------------------------+
                    |                                             |
           [PREFLIGHT PASSED]                            [PREFLIGHT BLOCKED]
                    |                                             |
                    v                                             v
+---------------------------------------+       +---------------------------------------+
|     GENUINE OBSERVATION ENGINE        |       |        FAIL-CLOSED GATING             |
| - Connects to Live 5m Market Feed     |       | - Marks Session: BLOCKED              |
| - Ingests 5 Symbols Universe          |       | - Records Incident in Ledger          |
| - Validates Candle Geometric OHLCV    |       |   (INC-20261028-UPSTOX-IP-001)        |
| - Tracks Feed Continuity & Latency    |       | - Dispatches Operator Notification    |
| - Continuous Snapshot Bridge Hydration|       | - Zero Orders Dispatched (LOCKED)     |
| - Finalizes at 15:30 IST into Ledger  |       +---------------------------------------+
+---------------------------------------+
```

---

## 2. Core Scheduling Rules & Calendar Enforcements

1. **Exchange Timezone:** `Asia/Kolkata` (IST, UTC+05:30). Daylight Saving Time (DST) shifts do not apply.
2. **Observation Hours:** `09:15:00 – 15:30:00 IST` matching official NSE Cash Market regular trading hours.
3. **Calendar Awareness:**
   - **Weekends:** Automatically skipped. Saturday/Sunday advance to Monday 09:15 IST.
   - **Exchange Holidays:** Official NSE 2026 holidays (e.g. Republic Day, Holi, Good Friday, Independence Day, Diwali, etc.) are skipped automatically.
4. **Idempotency & Naming:**
   - Canonical format: `SESSION-YYYYMMDD-STAGE-B`.
   - Never schedules duplicate sessions for the same trading day.
5. **Process Singleton:**
   - Enforces an advisory file lock (`flock`) on `.stock_bot_runtime/daily_observation_scheduler.lock` with PID tracking in `.stock_bot_runtime/daily_observation_scheduler.pid`.
   - Prevents concurrent or duplicate scheduler processes.

---

## 3. Strict Preflight Safety Verification (Fail-Closed)

Before observation starts, 8 mandatory conditions are audited:
- **Safety Invariant 1:** `STOCK_BOT_LIVE_BROKER_ENABLED=false` (strictly locked).
- **Safety Invariant 2:** `RiskConfig.allow_resize is False` (frozen position sizing).
- **Safety Invariant 3:** `P4_FINAL_OUT_OF_SAMPLE_HOLDOUT` is sealed (0 accesses permitted).
- **Exchange Calendar:** `NSETradingCalendar.is_trading_day(target_date)` is True.
- **System Clock:** Synchronized with Asia/Kolkata.
- **Persistence Storage:** `paper/sessions/` and `.stock_bot_runtime/` writable.
- **Instrument Subscriptions:** Monitored universe (`ITC`, `RELIANCE`, `HDFCBANK`, `TCS`, `EICHERMOT`).
- **Upstox API Connectivity & Static-IP Allowlist:**
  - Evaluates account access via read-only funds probe (`/v3/user/get-funds-and-margin`).
  - **Fail-Closed Policy:** If Upstox static IP restriction (`UDAPI1221`) is encountered (e.g., prior to 7 November 2026 allowlist unlock), the session transitions to `BLOCKED`.
  - The incident `INC-20261028-UPSTOX-IP-001` remains in `AWAITING_OPERATOR_ACTION` status.
  - Zero broker orders dispatched.

---

## 4. Operator Commands Quick Reference

### 4.1 Check Scheduler Status & Next Scheduled Session
```bash
./scripts/check_daily_observation_scheduler.sh --status
```
*Output preview:*
```json
{
  "status": "ACTIVE",
  "pid": 28412,
  "is_locked": true,
  "current_time": "2026-11-03T09:15:00+05:30",
  "next_scheduled_session": {
    "date": "2026-11-03",
    "session_id": "SESSION-20261103-STAGE-B",
    "start_time": "2026-11-03T09:15:00+05:30",
    "market_window": "OPEN",
    "display": "Tuesday, 03 Nov 2026 09:15 IST (Market Open)"
  },
  "authority": "OBSERVATION_ONLY",
  "live_broker_locked": true
}
```

### 4.2 Start Persistent Daemon in Background
```bash
./scripts/start_daily_observation_scheduler.sh
```

### 4.3 Stop Scheduler Daemon Cleanly
```bash
./scripts/stop_daily_observation_scheduler.sh
```

### 4.4 Run a Single Calendar Check & Preflight Probe
```bash
.venv/bin/python -m trading.observation.daily_scheduler --preflight
```

---

## 5. Systemd Persistent Startup Configuration

To ensure the scheduler runs continuously after Ubuntu login or system boot:

1. Copy the unit file into your systemd user configuration directory:
   ```bash
   mkdir -p ~/.config/systemd/user/
   cp systemd/stock-bot-observation.service ~/.config/systemd/user/
   ```

2. Reload systemd user daemon and enable service:
   ```bash
   systemctl --user daemon-reload
   systemctl --user enable stock-bot-observation.service
   systemctl --user start stock-bot-observation.service
   ```

3. Verify status:
   ```bash
   systemctl --user status stock-bot-observation.service
   ```

---

## 6. Desktop Dashboard & API Integration

- **Dashboard UI (`http://127.0.0.1:8766/`):**
  - Controlled Observation tab includes an **Automatic Daily Observation Scheduler Card**:
    - **Next Scheduled Run:** Date & time display (e.g. `Tuesday, 03 Nov 2026 09:15 IST`).
    - **Countdown to Open:** Minutes remaining until market open or active state.
    - **Process Status:** Active Daemon PID and heartbeat status.
    - **Trigger Check Button:** Operator can trigger an immediate calendar evaluation.
- **REST Endpoints:**
  - `GET /api/observation/scheduler`: Returns real-time scheduler state and next session.
  - `POST /api/observation/scheduler/trigger`: Initiates an immediate scheduler tick.

---

## 7. Automated Test Verification

All scheduler unit and integration tests are verified:
```bash
.venv/bin/pytest tests/observation/test_daily_observation_scheduler.py tests/desktop/test_observation_dashboard_backend_integration.py -v
```
- **11/11 Daily Scheduler Tests Passed.**
- **8/8 Desktop Integration Tests Passed.**
- **7/7 Release Gate Pipeline Certified (PASS).**

