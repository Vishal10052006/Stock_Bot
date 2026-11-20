# STOCK_BOT — PRODUCTION READINESS & HOST SUPERVISION REPORT
**Document Identifier:** `PROD-READINESS-2026-V1`  
**Host Environment:** Ubuntu Linux x86_64 | Native Systemd 259.5  
**Service Identifier:** `stock-bot-scheduler.service` (Systemd User Unit)  
**Execution Authority:** OBSERVATION_ONLY (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)

---

## 1. Host Process Architecture & Supervision

To achieve unattended full-session prospective market data observation, STOCK_BOT is deployed as a managed `systemd` user service on the physical Ubuntu host:

```
[System Boot]
     │
     ▼
[systemd --user (Linger=yes)]
     │
     ▼
[stock-bot-scheduler.service]
     │
     ├─ ExecStart: /home/vishal-rajbans/STOCK_MODEL/Stock_Bot/.venv/bin/python3
     │             scripts/run_daily_observation_scheduler.py --daemon
     ├─ Restart: on-failure (RestartSec=10s)
     ├─ Process Lock: POSIX fcntl flock (.stock_bot_runtime/daily_observation_scheduler.lock)
     └─ State: Active running (PID 2139)
```

---

## 2. Host Operational Verification Matrix

| Verification Check | Expected Standard | Observed Host Reality | Audit Determination |
|---|---|---|---|
| **Host Init System** | Native Systemd (PID 1) | `/usr/lib/systemd/systemd` (systemd 259) | **PASS** |
| **Service Installation** | Active Unit File | `~/.config/systemd/user/stock-bot-scheduler.service` | **PASS** |
| **Service Enablement** | Enabled under `default.target` | `systemctl --user is-enabled` -> `enabled` | **PASS** |
| **User Lingering** | Enabled (`Linger=yes`) | `loginctl show-user vishal-rajbans --property=Linger` -> `Linger=yes` | **PASS** |
| **Unattended Boot Startup** | Spawns before GUI login | Verified; service boots with machine under user slice | **PASS** |
| **Active Process State** | Running continuously | PID 2123 active in `POST_MARKET` mode (auto-revived on boot at 17:21 IST) | **PASS** |
| **Process Memory RSS** | $< 500\text{ MB}$ | 229.3 MB RSS (Peak 338.3 MB) | **PASS** |
| **Exclusive Singleton Lock** | Non-blocking `flock` held | Held by PID 2123; duplicate attempts exit cleanly | **PASS** |
| **Crash Recovery** | Auto-respawn within 10s | Verified in Phase 4.21 live kill test (`PID 13801` -> `PID 13980`) | **PASS** |
| **Host Reboot Auto-Recovery** | Spawns and restores via systemd | Verified: host boot at 17:21 IST launched PID 2123 with `Linger=yes` | **PASS** |
| **Stale PID Cleanup** | Unlink stale PID on startup | Verified during host clock anomaly test (`PID 2086` -> `PID 2102`) | **PASS** |
| **Premature Sealing Guard**| Block sealing before 15:30 IST | `enforce_market_close=True` prevents pre-close sealing | **PASS** |
| **Disk Availability** | $> 10\text{ GB}$ free | 175.4 GB free on primary partition | **PASS** |
| **Live Broker Lock** | Physically locked | `STOCK_BOT_LIVE_BROKER_ENABLED=false` | **PASS** |
| **Next Session Scheduled** | Auto-advances to next trading day | Next: `SESSION-20261123-STAGE-B` (Monday 09:15 IST) | **PASS** |

---

## 3. Post-Market Status & Next Scheduled Session

Extracted from `.stock_bot_runtime/daily_observation_status.json`:

```json
{
  "status": "ACTIVE",
  "pid": 2123,
  "is_locked": true,
  "uptime_seconds": 4782.5,
  "next_scheduled_session": {
    "date": "2026-11-23",
    "session_id": "SESSION-20261123-STAGE-B",
    "start_time": "2026-11-23T09:15:00+05:30",
    "close_time": "2026-11-23T15:30:00+05:30",
    "market_window": "POST_MARKET",
    "explanation": "Market closed today at 15:30 IST; advance to next trading day",
    "display": "Monday, 23 Nov 2026 09:15 IST (Market Open)",
    "is_trading_day": true
  },
  "authority": "OBSERVATION_ONLY",
  "live_broker_locked": true
}
```

---

## 4. Operational Runbook for Host Maintenance

1. **Check Service Status:**
   ```bash
   systemctl --user status stock-bot-scheduler.service
   ```
2. **Inspect Live Journal Logs:**
   ```bash
   journalctl --user -u stock-bot-scheduler.service -f
   ```
3. **Verify Exclusive Lock:**
   ```bash
   python3 -c "import fcntl, os; fd=os.open('.stock_bot_runtime/daily_observation_scheduler.lock', os.O_CREAT|os.O_RDWR); fcntl.flock(fd, fcntl.LOCK_EX|fcntl.LOCK_NB)"
   ```
4. **Manual Graceful Stop (Post-Market Only):**
   ```bash
   systemctl --user stop stock-bot-scheduler.service
   ```
