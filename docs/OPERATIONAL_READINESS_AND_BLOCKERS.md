# STOCK_BOT — OPERATIONAL READINESS & DEPENDENCY BLOCKER REGISTER

**Document Status:** ACTIVE OPERATIONAL AUDIT  
**Audit Date:** 2026-11-23 (21:36 IST)  
**Operational Verdict:** `OPERATIONAL_READINESS_PARTIAL`  

---

## 1. RUNTIME SUPERVISOR STATE

| Parameter | Observed State | Validation Status |
|---|---|---|
| **Daemon Process ID** | PID `2299` | ACTIVE & RUNNING |
| **Process Advisory Lock** | `.stock_bot_runtime/daily_observation_scheduler.lock` | LOCKED (Advisory flock) |
| **Scheduler State Store** | `paper/sessions/scheduler_state.json` | SYNCHRONIZED |
| **Runtime Status Store** | `.stock_bot_runtime/daily_observation_status.json` | UPDATED (2026-11-23 21:36 IST) |
| **Current Market Window** | `POST_MARKET` | Market closed for trading day |
| **Next Target Date** | `2026-11-25` | Wednesday regular session |
| **Next Session ID** | `SESSION-20261125-STAGE-B` | SCHEDULED |
| **Holiday Handling** | `2026-11-24` correctly recognized as **Gurunanak Jayanti** | VERIFIED |

---

## 2. UPSTOX CONNECTIVITY, DNS & EGRESS IP DIAGNOSTICS

An empirical diagnostic probe was executed on 2026-11-23:

| Diagnostic Probe | Execution Context | Result | Analysis & Meaning |
|---|---|---|---|
| **DNS Resolution (`api.upstox.com`)** | Host Network (Unrestricted) | **`172.64.147.179`** | Upstox API domain resolves successfully on live network |
| **DNS Resolution (`api.upstox.com`)** | Standard Sandbox (Default) | `[Errno -3] Name resolution failure` | Standard sandbox blocks external network by design |
| **Host Public Egress IP** | Host Network (Unrestricted) | **`157.49.46.16`** | Actual public IP requiring Upstox Developer Console allowlisting |
| **Host Public Egress IP** | Standard Sandbox (Default) | `UNAVAILABLE (NO NETWORK / SANDBOX)` | Offline diagnostic fallback |
| **Upstox Static IP Requirement** | Upstox API Gateway | **`UDAPI1221` (HTTP 401)** | Upstox rejects requests from non-whitelisted egress IPs |
| **Access Token Status** | Shell Environment | Empty / Unset | Requires live token export prior to session start |

---

## 3. ACTIVE BLOCKERS & MITIGATION REGISTER

| Blocker ID | Domain | Dependency Description | Impact | Objective Unblocking Condition | Status |
|---|---|---|---|---|---|
| **BLK-EXT-01** | External Network | Upstox API DNS transport failure (`[Errno -3]`) in sandbox | Prevented live feed preflight for Session 2026-11-23 | Host network access; verified resolved outside sandbox | **RESOLVED & VERIFIED** |
| **BLK-EXT-02** | External Provider | Upstox Static IP Allowlisting [UDAPI1221] for IP `157.49.46.16` | Rejects API calls with HTTP 401 | Host IP allowlisted in Developer Console; HTTP 200 OK | **RESOLVED & VERIFIED** |
| **BLK-DAT-01** | Market Schedule | Block 5 Sessions 4 & 5 holding horizon completion | Blocks premature settlement of Block 5 | Passage of market time through Nov 26 15:30 IST | `BLOCKED_DATA` |
| **BLK-DEP-01** | Protocol Sequence| Block 6 Prediction generation | Prohibited until Block 5 formally settles | Successful settlement of Block 5 on Nov 26 | `BLOCKED_DEPENDENCY` |
| **BLK-PRD-40** | Predictive Alpha | Completion of 40 independent prospective observation blocks | Blocks commercial live trading activation | 200 trading sessions across 40 consecutive blocks | `BLOCKED_DATA` |

---

## 4. FAIL-CLOSED RECOVERY & RESILIENCE PROOFS
1. **Clean Failure on DNS Transport:** When DNS failed on Nov 23, the daemon recorded preflight failure, set `lifecycle_state="BLOCKED"`, preserved the incident, and scheduled the next session without crashing.
2. **Zero Data Fabrication:** No missing bars were substituted with synthetic data; `received_bars=0` was recorded honestly.
3. **Verified Live Upstox Authorization:** Both `/v3/feed/market-data-feed/authorize` and `/v3/user/get-funds-and-margin` return HTTP 200 OK with `157.49.46.16` allowlisted; WebSocket URI `wss://wsfeeder-api.upstox.com/...` retrieved successfully.
4. **Stale Lock Safety:** Process liveness detection protects against deadlocks across system reboots.
