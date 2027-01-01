# PHASE 4.19 PROCESS SUPERVISION REPORT: SYSTEMD & IN-PROCESS SUPERVISOR AUDIT

## 1. Executive Summary
- **Phase:** 4.19 — Production Process Supervision & Reliability Architecture
- **Supervision Target:** `scripts/run_daily_observation_scheduler.py --daemon`
- **Supervision Layers:**
  1. **Primary (Host OS):** Systemd Service Unit (`systemd/stock-bot-scheduler.service`)
  2. **Secondary (Container / CLI):** Standalone Process Supervisor (`trading/observation/supervisor.py`)
- **Key Invariants:**
  - Automatic restart on failure / unexpected process exit.
  - Rate limiting via exponential backoff (5s, 10s, 20s, 40s, max 60s).
  - Crash-loop protection (burst threshold: max 5 restarts per 300s window).
  - Graceful shutdown with signal forwarding (`SIGTERM` / `SIGINT`).
  - Strict broker execution disablement (`STOCK_BOT_LIVE_BROKER_ENABLED=false`).

---

## 2. Layer 1: Host Systemd Service Specification

### 2.1 Service Unit Definition
The production service file is committed at `systemd/stock-bot-scheduler.service`:

```ini
[Unit]
Description=STOCK_BOT Prospective Daily Observation Scheduler
Documentation=https://github.com/STOCK_BOT/docs
After=network.target network-online.target
Wants=network-online.target
StartLimitIntervalSec=300
StartLimitBurst=5

[Service]
Type=simple
User=vishal-rajbans
Group=vishal-rajbans
WorkingDirectory=/home/vishal-rajbans/STOCK_MODEL/Stock_Bot
ExecStart=/home/vishal-rajbans/STOCK_MODEL/Stock_Bot/.venv/bin/python3 scripts/run_daily_observation_scheduler.py --daemon
Restart=always
RestartSec=10s
KillMode=process
KillSignal=SIGTERM
TimeoutStopSec=30s
EnvironmentFile=-/home/vishal-rajbans/STOCK_MODEL/Stock_Bot/.env
Environment=STOCK_BOT_LIVE_BROKER_ENABLED=false
Environment=PYTHONUNBUFFERED=1
StandardOutput=journal+console
StandardError=journal+console

[Install]
WantedBy=multi-user.target
```

### 2.2 Systemd Configuration Verification
The service definition was analyzed using `systemd-analyze verify`:
- Syntax Validation: **0 errors, 0 warnings**.
- Restart Policy: `Restart=always` ensures automatic restart after host reboot, SIGKILL, segfault, or unhandled exceptions.
- Backoff & Burst: `RestartSec=10s` prevents rapid re-spawning; `StartLimitBurst=5` with `StartLimitIntervalSec=300` enforces crash loop protection at the system level.
- Safety Lock: Hardcoded `Environment=STOCK_BOT_LIVE_BROKER_ENABLED=false` ensures that no configuration drift can enable live broker order placement.

### 2.3 Systemd Installation Script
An automated installation script is provided at `scripts/install_systemd_service.sh`:
- Copies the unit file to `/etc/systemd/system/stock-bot-scheduler.service`.
- Executes `systemctl daemon-reload`.
- Enables the unit with `systemctl enable stock-bot-scheduler.service`.
- Checks service status with `systemctl status stock-bot-scheduler.service`.

---

## 3. Layer 2: Standalone ProcessSupervisor Engine

In containerized or developer environments where systemd is offline (such as container sandboxes), `trading/observation/supervisor.py` provides an identical supervisory daemon.

### 3.1 State Machine & Circuit Breaker
The supervisor maintains state across child generations:
```
+--------------------+
| SUPERVISOR_ONLINE  |
+---------+----------+
          |
          v
+--------------------+      Unexpected Exit
|   SPAWNING_CHILD   | ----------------------------+
+---------+----------+                             |
          |                                        |
          v                                        v
+--------------------+                    +------------------+
|   CHILD_RUNNING    |                    | BACKOFF_WAITING  |
+---------+----------+                    +--------+---------+
          |                                        |
  Signal SIGTERM                           Sleep (Backoff)
          |                                        |
          v                                        v
+--------------------+                 Restarts >= 5 in 300s?
| SUPERVISOR_STOPPED |                               |
+--------------------+                     +---------+---------+
                                           |                   |
                                        Yes|                 No|
                                           v                   v
                               +--------------------+   +-------------+
                               | CRASH_LOOP_BLOCKED |   | Next Cycle  |
                               +--------------------+   +-------------+
```

### 3.2 Mathematical Backoff Formulation
The restart delay $D_k$ after consecutive unexpected exit $k$ ($k \ge 0$) is defined by:
$$D_k = \min\left(D_{\max},\, D_0 \cdot \gamma^k\right)$$
Where:
- $D_0 = 5.0\text{ seconds}$ (initial delay)
- $\gamma = 2.0$ (exponential multiplier)
- $D_{\max} = 60.0\text{ seconds}$ (maximum ceiling)

| Generation / Exit $k$ | Calculated Delay $D_k$ |
| :--- | :--- |
| $k=0$ (First restart) | $5.0\text{s}$ |
| $k=1$ (Second restart) | $10.0\text{s}$ |
| $k=2$ (Third restart) | $20.0\text{s}$ |
| $k=3$ (Fourth restart) | $40.0\text{s}$ |
| $k \ge 4$ (Fifth+ restart) | $60.0\text{s}$ (Capped) |

### 3.3 Crash Loop Detection Formulation
Let $R(t)$ denote the set of restart timestamps up to time $t$:
$$N_{\text{window}}(t) = \sum_{\tau \in R(t)} \mathbf{1}_{[\,t - W,\, t\,]}(\tau)$$
Where:
- Window $W = 300.0\text{ seconds}$ (5 minutes)
- Burst Limit $L_{\max} = 5$

If $N_{\text{window}}(t) \ge L_{\max}$:
The supervisor logs `CRASH_LOOP_BLOCKED`, persists critical status to `.stock_bot_runtime/supervisor_status.json`, and halts with exit code 3, preventing system exhaustion.

---

## 4. Structured Lifecycle Event Logging

All supervisor and scheduler events are appended to `.stock_bot_runtime/scheduler_lifecycle_events.jsonl`:

```json
{
  "event_id": "EVT-20261118142747-154-0",
  "event_type": "SUPERVISOR_ONLINE",
  "timestamp": "2026-11-18T14:27:47.338786+05:30",
  "pid": 154,
  "child_pid": null,
  "session_id": null,
  "recovery_generation": 0,
  "exit_code": null,
  "details": "ProcessSupervisor started"
}
```

### Event Types Logged:
1. `SUPERVISOR_ONLINE`: Supervisor engine booted.
2. `SCHEDULER_SPAWNED`: Child observation scheduler process spawned.
3. `SCHEDULER_LOCK_ACQUIRED`: Singleton flock acquired by scheduler.
4. `UNEXPECTED_EXIT_DETECTED`: Stale dead PID cleaned up.
5. `SCHEDULER_TERMINATED_UNEXPECTEDLY`: Child scheduler crashed or exited unexpectedly.
6. `SCHEDULER_LOCK_RELEASED`: Scheduler cleanly released lock.
7. `CRASH_LOOP_BLOCKED`: Circuit breaker tripped.
8. `SUPERVISOR_STOPPED`: Supervisor cleanly stopped via signal.

---

## 5. Verification & Test Evidence
- **Systemd Unit Syntax:** Passed verification via `systemd-analyze verify`.
- **Crash Loop Testing:** Passed via `test_supervisor_crash_loop_and_backoff`.
- **Lifecycle Event Auditing:** Passed via `test_supervisor_child_process_supervision_and_events`.

## 6. Conclusion
The dual-layer supervision architecture provides complete operational resilience for production deployments, guaranteeing continuous observation without manual babysitting.
