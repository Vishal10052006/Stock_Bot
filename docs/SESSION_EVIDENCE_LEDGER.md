# Session Evidence Ledger

**Audit Baseline:** 2026-11-01 (Post-Integrity Audit)  
**Storage Mechanism:** Append-Only JSON Lines (`paper/sessions/session_evidence_ledger.jsonl`)  
**Incidents Registry:** Structured JSON (`paper/sessions/operational_incidents.json`)  
**Repository Branch:** `feat/module1-paper-evidence-integrity`  
**Governance Authority:** `OBSERVATION_ONLY` (Live broker order routing locked)

---

## 1. Multi-Session Qualification Ledger

Below is the auditable record of all controlled observation sessions evaluated under the [Controlled Observation Qualification Protocol](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/CONTROLLED_OBSERVATION_QUALIFICATION_PROTOCOL.md) and verified by the [Qualification Ledger Integrity Audit](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/QUALIFICATION_LEDGER_INTEGRITY_AUDIT.md).

| Session ID | Trading Date | Calendar Phase | Feed Provenance | Preflight | Bars Reconciled | Cycles | Broker Orders | Status | Qualification Verdict |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **`SESSION-20261027-STAGE-B`** | 2026-10-27 | Full Session | `LIVE_5M_CANDLE_FEED` | PASSED | 375 / 375 (100%) | 375 | 0 | **`QUALIFIED`** | Passed all 15 operational observation dimensions and fail-closed gates |
| **`STAGE_B_OBS_20261028_035459`** | 2026-10-28 | Mid-Day Spot Check (3.59s) | `LIVE_5M_CANDLE_FEED` | PASSED | 10 / 375 (2.67%) | 2 | 0 | **`INCOMPLETE`** | 3.59s spot check (10 bars); $<95\%$ bars breaks consecutive qualification streak |
| **`SESSION-20261029-STAGE-B`** | 2026-10-29 | Scheduled | `LIVE_5M_CANDLE_FEED` | BLOCKED | 0 / 375 (0%) | 0 | 0 | **`BLOCKED`** | Account preflight halted closed by Upstox static IP allowlist restriction (`UDAPI1221`) |
| **`SESSION-20261102-STAGE-B`** | 2026-11-02 | Scheduled (Monday) | `LIVE_5M_CANDLE_FEED` | PENDING | 0 / 375 (0%) | 0 | 0 | **`PENDING_EXECUTION`** | Scheduled for Monday Nov 2. Preflight probed Sunday Nov 1 (fail-closed, market closed). Excluded from $n$. |

---

## 2. Streak Policy & Consecutiveness Rules

To prevent survivorship bias and maintain strict trading system reliability:
1. **Consecutive Streak Reset:** A genuine trading session that fails or is blocked (e.g. Session 3) **resets the consecutive qualification streak to 0**. A continuous 3-session streak cannot bridge over an unoperated trading day.
2. **Partial / Mid-Day Sessions:** A session receiving $<95\%$ of required bars is classified as `INCOMPLETE` and resets the streak. (Session 2 reclassified from QUALIFIED to INCOMPLETE).
3. **Pending / Future Sessions:** Scheduled future sessions (`PENDING_EXECUTION`) are excluded from the attempted denominator ($n$) and do not reset or advance the streak.
4. **Non-Trading Days:** Saturdays, Sundays, and exchange holidays are not trading days; they do not enter the denominator and do not reset the streak.
5. **Current Reconciled Audit State:**
   - Attempted Sessions ($n$): **`3`**
   - Qualified Sessions ($k$): **`1`** (Session 1)
   - Incomplete Sessions: **`1`** (Session 2)
   - Blocked Sessions: **`1`** (Session 3)
   - Failed Sessions: **`0`**
   - Pending Execution Sessions: **`1`** (Session 4, Monday)
   - Current Consecutive Streak: **`0`**
   - Longest Historical Streak: **`1`**
   - Target Consecutive Sessions: **`3`**
   - Remaining Consecutive Sessions Needed: **`3`** (Starting from next operational trading day)

---

## 3. Session Detail Records

### Session 1: Tuesday, October 27, 2026 (`SESSION-20261027-STAGE-B`)
- **Git Commit:** `0769dbfe52f8dc79a36289d88f787b44234e9e84`
- **Execution Mode:** Paper execution simulator with conservative statutory cost model.
- **Symbols Monitored:** `RELIANCE`, `TCS`, `INFY`, `HDFCBANK`, `ICICIBANK`.
- **Feed Continuity:** Zero missing intervals across 75 5-minute rollover cycles per symbol (375 total bars).
- **Inference & Strategy:** 375 inference passes completed with verifiable model lineage (`phase9-logistic-v1`).
- **Paper Trading Events:** 24 paper lifecycle transitions recorded.
- **Portfolio Accounting:** Cash conservation verified ($|\Delta\text{Cash}| = ₹0.0000$).
- **Status:** **`QUALIFIED`** (Streak = 1).

### Session 2: Wednesday, October 28, 2026 (`STAGE_B_OBS_20261028_035459`)
- **Git Commit:** `0769dbfe52f8dc79a36289d88f787b44234e9e84`
- **Execution Mode:** Stage B Live Observation spot check.
- **Start / End Timestamps:** `2026-10-28T03:54:59.048767Z` to `2026-10-28T03:55:02.637414Z` (09:24:59–09:25:02 IST).
- **Runtime Duration:** 3.59 seconds (2 execution cycles).
- **Symbols Monitored:** 5 NSE core constituents.
- **Bars Received:** 10 bars / 375 expected ($2.67\%$ completeness).
- **Audit Findings:** Truncated run did not operate full session; fails 95% bar threshold of Gate 5.
- **Status:** **`INCOMPLETE`** (Streak resets to 0; longest = 1).

### Session 3: Thursday, October 29, 2026 (`SESSION-20261029-STAGE-B`)
- **Git Commit:** `5f3070a883aa1b1f75a0160c567f3e9be2394bcf`
- **Execution Preflight:** Executed `scripts/preflight_session_readiness.py`.
- **Preflight Outcome:** Exit Code 1 (`BLOCKED`).
- **Diagnostic Cause:** Upstox read-only user margin/profile endpoint rejected request with HTTP 401:
  ```text
  Upstox API HTTP 401 [UDAPI1221]: The API you are trying to access is permitted only
  when requested from the static IP configured in your account.
  ```
- **Fail-Closed Behavior:** The engine aborted execution prior to market open. Zero synthetic data was substituted, zero broker calls were dispatched, and the pipeline halted cleanly.
- **Status:** **`BLOCKED`** (Operational Incident Logged: `INC-20261028-UPSTOX-IP-001`; Streak remains 0).

### Session 4: Monday, November 2, 2026 (`SESSION-20261102-STAGE-B`)
- **Git Commit:** `5f3070a883aa1b1f75a0160c567f3e9be2394bcf`
- **Scheduled Trading Day:** Monday, November 2, 2026 (Active NSE Session).
- **Readiness Probe:** Evaluated at 2026-11-02T09:15:00 IST. Host public egress IP requires Upstox Developer Console allowlisting.
- **Audit Findings:** Session observation cannot proceed until operator allowlists host egress in the Developer Console. In accordance with fail-closed governance, unattempted/pending sessions are excluded from attempted session count ($n=3$) so future or unobserved sessions do not penalize reliability rates.
- **Status:** **`PENDING_EXECUTION`** (Awaiting operator allowlist action; does not advance or reset streak).

---

## 4. Operational Incidents Ledger

### Incident `INC-20261028-UPSTOX-IP-001`
- **Session ID:** `SESSION-20261029-STAGE-B, SESSION-20261102-STAGE-B`
- **First Occurrence:** `2026-10-28T09:32:30+05:30`
- **Affected Components:**
  - `trading/live/upstox_risk_context.py`
  - `scripts/preflight_session_readiness.py`
- **Affected Symbols:** ALL (Account-Level Preflight Gate)
- **Status:** `AWAITING_OPERATOR_ACTION` (Manual Allowlist Registration Required in Upstox Developer Console)
- **Root Cause Analysis:**  
  The Upstox developer account enforces a server-side static egress IP allowlist restriction (`UDAPI1221`). When the host executes from a dynamic IP or inside an isolated network sandbox without IP whitelisting, the account-level read-only risk preflight fails closed.
- **Dynamic Host Public Egress IP Discovery:**  
  The current public egress IP must be dynamically verified via `scripts/preflight_session_readiness.py` or `trading/live/upstox_risk_context.py:discover_outbound_ip()`. (Never hardcoded to any permanent address).
- **Remediation Action:**  
  1. Log in to [Upstox Developer Console](https://account.upstox.com/developer/apps).
  2. Locate the App Static IP Allowlist setting.
  3. Enter the current verified host public egress IP.
  4. Confirm save, then execute `.venv/bin/python scripts/preflight_session_readiness.py --json` to verify HTTP 200 accessibility.
- **Lifecycle Transition:** Incident remains in `AWAITING_OPERATOR_ACTION` until operator updates the allowlist and verified probe succeeds.
