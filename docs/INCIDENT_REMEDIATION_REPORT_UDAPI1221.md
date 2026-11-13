# Incident Remediation Report: Upstox Static IP Restriction (UDAPI1221)

**Incident ID:** `INC-20261028-UPSTOX-IP-001`  
**Date Logged:** 2026-10-28T09:32:30+05:30  
**Audit Evaluation Date:** 2026-11-01T13:14:19+05:30  
**Severity:** High (Operational Qualification Blocker)  
**Remediation Status:** **`BLOCKED (UNRESOLVED MANUAL DEPENDENCY)`**  
**Affected Sessions:** Session 3 (`SESSION-20261029-STAGE-B`), Session 4 (`SESSION-20261102-STAGE-B`)  
**Affected Components:** `trading/live/upstox_risk_context.py`, `scripts/preflight_session_readiness.py`

---

## 1. Executive Incident Summary

During the preflight execution for Session 3 and Session 4, the account-level read-only risk context observer was blocked by the Upstox API:

```text
Upstox API HTTP 401 [UDAPI1221]: The API you are trying to access is permitted only
when requested from the static IP configured in your account.
```

The system behaved in strict compliance with the **fail-closed invariant**:
- The preflight validation script halted with **exit code 1**.
- Zero live broker orders were submitted (`orders_submitted = 0`).
- No synthetic ticks or historical fixtures were substituted for live market data.
- The scheduled session was marked as **`BLOCKED`**, and the operational incident was recorded in [`paper/sessions/operational_incidents.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/operational_incidents.json).

---

## 2. Network Egress Diagnostic & Root Cause

An automated network egress probe was executed via [`scripts/preflight_session_readiness.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/scripts/preflight_session_readiness.py):

```json
"environment_config": {
  "upstox_access_token_present": true,
  "upstox_token_length": 337,
  "upstox_token_redacted": "eyJ0...ZSyE",
  "outbound_public_ip": "49.36.185.1",
  "upstox_developer_console": "https://account.upstox.com/developer/apps"
}
```

### Root Cause
1. **Upstox Server-Side Security Enforcement:** Upstox developer apps require all account-level API calls (such as `/v3/user/get-funds-and-margin` and `/v2/user/profile`) to originate from an allowlisted static public IPv4 address configured in the developer portal.
2. **Egress IP Mismatch:** The current public egress IP used by the host machine is **`49.36.185.1`**. This IP address is not registered in the Upstox Developer Console app settings.
3. **Sandbox Isolation Impact:** In standard isolated sandbox environments without network egress, name resolution fails (`Errno -3`), which also fails closed safely. When network access is permitted, direct requests reach Upstox but are rejected by error code `UDAPI1221`.

---

## 3. Policy on Consecutive Qualification Streak

Under the [Controlled Observation Qualification Protocol](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/CONTROLLED_OBSERVATION_QUALIFICATION_PROTOCOL.md), sustained operational reliability requires **three consecutive qualified genuine NSE sessions**.

The policy rules governing streaks are strictly audited:
1. **Reset on Blocker:** A genuine NSE trading session that is `BLOCKED` (such as October 29) **resets the consecutive qualification streak to 0**. A bot cannot claim a streak across skipped or blocked market days.
2. **Reset on Incomplete:** Any session that does not receive $\ge 95\%$ of expected bars (e.g., partial mid-day run) is classified as `INCOMPLETE` and resets the streak.
3. **Preservation on Non-Trading Days:** Weekends and exchange holidays are not trading sessions; they do not count in the denominator and do not reset the streak.
4. **Denominator Preservation:** All attempted trading sessions (Qualified, Blocked, Failed, Incomplete) are preserved in the historical denominator to avoid survivorship bias.

### Current Streak State
- **Historical Sessions Attempted:** 4 (`SESSION-20261027-STAGE-B`, `STAGE_B_OBS_20261028_035459`, `SESSION-20261029-STAGE-B`, `SESSION-20261102-STAGE-B`)
- **Total Qualified Sessions:** 2
- **Total Blocked Sessions:** 2
- **Longest Historical Streak:** 2
- **Current Consecutive Streak:** **`0`**
- **Remaining Consecutive Sessions Needed:** **`3`**

---

## 4. Exact Manual Remediation Required

Because the Upstox Developer Console requires account-holder authentication via phone OTP / credentials, **this step cannot and must not be performed automatically by code**.

The account owner must execute the following manual configuration:

1. Open a browser and sign in to the **[Upstox Developer Console](https://account.upstox.com/developer/apps)**.
2. Under "My Apps", click on the active application registered for STOCK_BOT.
3. Locate the **"IP Whitelist"** or **"Static IP Configuration"** section.
4. Enter the current host public egress IP:
   ```text
   49.36.185.1
   ```
5. Click **"Save Changes"** or **"Update App"**.
6. (Optional) If the host is on a dynamic residential ISP connection whose IP changes upon router restart, ensure the new IP is updated prior to market open, or configure a fixed static egress proxy.

---

## 5. Verification Protocol

Once the account owner has allowlisted `49.36.185.1`, verify connectivity by executing:

```bash
.venv/bin/python3 scripts/preflight_session_readiness.py --json
```

### Expected Success Criteria
1. Script exit code: **`0`**
2. `risk_context_diagnostics.status`: **`PASS`**
3. `risk_context_diagnostics.http_code`: **`200`**
4. `risk_context_diagnostics.account_accessible`: **`true`**
5. `safety_invariants.live_broker_locked.status`: **`PASS`**

Once verified on an active NSE trading day, Incident `INC-20261028-UPSTOX-IP-001` will transition from `BLOCKED` to `RESOLVED`, and Session 4 can proceed with live observation.
