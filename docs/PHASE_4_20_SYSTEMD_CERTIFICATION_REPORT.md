# PHASE 4.20 SYSTEMD CERTIFICATION REPORT: HOST SERVICE AUDIT & RUNTIME CLASSIFICATION

## 1. Executive Summary
- **Phase:** 4.20 — Host Service Certification & Environment Verification
- **Target Service Unit:** `systemd/stock-bot-scheduler.service`
- **Installer Script:** `scripts/install_systemd_service.sh`
- **Host Architecture:** Linux x86_64 (Ubuntu containerized environment)
- **Primary Finding:** The systemd unit file is syntactically valid and fully compliant with systemd v245+ specifications. However, inside the current runtime container, PID 1 is `/home/vishal-rajbans/.gemini/bin/agy`, resulting in an offline systemd control bus (`Host is down`). For this execution environment, process supervision is actively handled by `ProcessSupervisor`.

---

## 2. Systemd Unit Specification & Verification

### 2.1 Service Definition
The authoritative unit configuration is committed at `systemd/stock-bot-scheduler.service`:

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

### 2.2 Syntax & Directive Validation
Executed `systemd-analyze verify systemd/stock-bot-scheduler.service`:
- Return Code: **0 (PASS)**.
- Unit Directives:
  - `Restart=always` & `RestartSec=10s`: Enforces unconditional process restart with a 10-second dampening delay.
  - `StartLimitBurst=5` & `StartLimitIntervalSec=300`: Restricts crash frequency to at most 5 attempts per 5-minute window.
  - `Environment=STOCK_BOT_LIVE_BROKER_ENABLED=false`: Hardcoded environment-level lock preventing live broker order submission.
  - `KillMode=process` & `KillSignal=SIGTERM`: Ensures clean signal delivery to the scheduler daemon before SIGKILL escalation (`TimeoutStopSec=30s`).

---

## 3. Host Init System & Systemctl Probe

To avoid mistaking static syntax validation for live daemon operation, direct runtime inspection was performed on the host:

### 3.1 PID 1 Process Inspection
```bash
$ ps -p 1 -o pid,comm,args
    PID COMMAND         COMMAND
      1 exe             /home/vishal-rajbans/.gemini/bin/agy
```
**Finding:** The init system of this execution namespace is `/home/vishal-rajbans/.gemini/bin/agy` (the Antigravity agent harness), not `/sbin/init` or `/lib/systemd/systemd`.

### 3.2 Systemctl Bus Query
```bash
$ systemctl status stock-bot-scheduler.service
System has not been booted with systemd as init system (PID 1). Can't operate.
Failed to connect to system scope bus via local transport: Host is down
```
**Finding:** The systemd D-Bus broker is not running in this container environment. Consequently, `systemctl` commands cannot control background units in this session namespace.

---

## 4. Operational Dual-Layer Architecture

Because production deployments may run on bare-metal Ubuntu hosts (with native systemd) or inside isolated Docker/container sandboxes (without systemd as PID 1), the architecture provides dual-layer supervision:

```
+--------------------------------------------------------------------------+
|                        DEPLOYMENT TOPOLOGY CHOICE                        |
+------------------------------------+-------------------------------------+
                                     |
           +-------------------------+-------------------------+
           |                                                   |
           v                                                   v
   [ Bare-Metal / VM ]                               [ Containerized Runtime ]
  (PID 1 = /sbin/init)                             (PID 1 = Agent / Wrapper)
           |                                                   |
           v                                                   v
[ Systemd Service Unit ]                             [ ProcessSupervisor ]
- Restart=always                                     - Exponential backoff
- StartLimitBurst=5/300s                             - Circuit breaker: 5/300s
- ExecStart=scripts/...                              - Signal forwarding (SIGTERM)
```

In the current environment, `ProcessSupervisor` (`scripts/run_supervised_scheduler.py`) provides the active supervision, restart recovery, exponential backoff, and crash loop protection.

---

## 5. Certification Status
- Unit File Validation: **PASS**.
- Host Service Enablement: **NOT_APPLICABLE (Container PID 1 is agy)**.
- Container Process Supervision: **PASS (via ProcessSupervisor)**.
