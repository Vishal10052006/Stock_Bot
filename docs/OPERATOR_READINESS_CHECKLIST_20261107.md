# STOCK_BOT — Operator Readiness Checklist for Saturday/Monday, 7–9 November 2026

**Document Reference:** `docs/OPERATOR_READINESS_CHECKLIST_20261107.md`  
**Scheduled Execution Window:** 7 November 2026 (Console Allowlist Unlock) $\rightarrow$ 9 November 2026 (NSE Opening Bell, 09:15 IST)  
**Governing Authority:** `ReviewAuthority.OBSERVATION_ONLY`  
**Live Broker Safety Lock:** `STOCK_BOT_LIVE_BROKER_ENABLED=false` (Permanently Locked)  

---

## 1. Background & Provider Constraint

The Upstox Developer Console enforces a provider-side restriction preventing modifications to the application's Static IP Allowlist until **7 November 2026**.

Because of this constraint:
- Preflight checks against account-level endpoints (`/v3/user/get-funds-and-margin`) currently fail closed with HTTP 401 `UDAPI1221`.
- The system correctly classifies Incident `INC-20261028-UPSTOX-IP-001` as `AWAITING_OPERATOR_ACTION`.
- Observation Session 4 (`SESSION-20261102-STAGE-B`) is held in `PENDING_EXECUTION` and does not count as an attempted observation session.
- Software-side infrastructure is 100% complete and verified with passing unit and integration suites.

This checklist provides the exact operational procedure for the human operator once the restriction lifts on **7 November 2026**.

---

## 2. Step-by-Step Operator Runbook (7 November 2026)

### Step 1: Discover Dynamic Host Egress IP
The host machine operates on Reliance Jio broadband which rotates public IPv4 addresses across router restarts and dynamically provisions temporary IPv6 privacy addresses (RFC 4941).

Run the automated external IP resolver from the repository root:
```bash
curl -s https://api64.ipify.org
```
*Note the returned IP (e.g. `49.36.185.xxx`). Do not guess or hardcode this value.*

---

### Step 2: Confirm Upstox Developer Application
1. Open a secure browser and log into the official Upstox Developer Console:
   [https://account.upstox.com/developer/apps](https://account.upstox.com/developer/apps)
2. Locate the registered application corresponding to the configured `UPSTOX_API_KEY`.
3. Verify the application status is `Active`.

---

### Step 3: Update Static IP Allowlist
1. In the application settings, navigate to **Security / Static IP Allowlist**.
2. Replace any stale IP address with the exact egress IP discovered in **Step 1**.
3. Save the updated configuration.

---

### Step 4: Verify Upstream Propagation
Upstream allowlist changes typically propagate across Upstox API gateways within 2 to 5 minutes.
Verify propagation by running the read-only non-intrusive preflight diagnostic probe:
```bash
.venv/bin/python -c "
from trading.live.upstox_risk_context import probe_upstox_connectivity
res = probe_upstox_connectivity()
print('Upstox Probe Status:', res['status'], '| Class:', res['classification'])
"
```
*Requirement: Must return `status: PASS` and classification `HTTP_200_OK`.*

---

### Step 5: Execute Official System Readiness Preflight
Run the canonical readiness script:
```bash
.venv/bin/python scripts/preflight_session_readiness.py
```
*Verification Gates:*
- `[1/6] Safety Invariants`: `PASS` (`LIVE_BROKER_LOCKED=true`, `SIZING_FROZEN=true`, `P4_SEALED=true`).
- `[2/6] Exchange Calendar`: Shows next eligible trading session (`09:15–15:30 IST`).
- `[3/6] Runtime Persistence`: SQLite databases pass `quick_check`.
- `[4/6] Network Ports`: Port 8766 accessible.
- `[5/6] Upstox Credentials`: OAuth token valid and outbound IP allowlisted.
- `[6/6] Overall Verdict`: `READY FOR CONTROLLED OBSERVATION`.

---

### Step 6: Verify Market Window Eligibility
*Session Rule: Observation sessions may execute ONLY during regular NSE cash trading hours (09:15–15:30 IST, Monday through Friday).*
- If 7 November 2026 is a Saturday, the preflight verification will confirm readiness, and live execution remains deferred to **Monday, 9 November 2026 at 09:15 IST opening bell**.

---

### Step 7: Launch Genuine Live Observation Session
On the morning of the eligible trading session (e.g. Monday, 9 November 2026 at 09:10 IST):
```bash
./start_all.sh
```
Or start the dedicated observation runner:
```bash
.venv/bin/python scripts/publish_live_review_snapshot.py
```
Confirm the Unified Desktop Shell is online:
[http://127.0.0.1:8766/](http://127.0.0.1:8766/)

---

### Step 8: Monitor Live Feed Freshness & Bar Reconciliation
During the active session:
1. Verify feed connection status is `CONNECTED`.
2. Inspect the **Symbol Freshness Table** on the dashboard; all 5 universe symbols (`ITC`, `RELIANCE`, `HDFCBANK`, `TCS`, `EICHERMOT`) must display `LIVE` status.
3. Confirm 5-minute candles are incrementally aggregated every 300 seconds.
4. Ensure zero live broker orders are placed (card displays `0 (LOCKED)`).

---

### Step 9: Post-Session Audit & Evidence Finalization
At 15:35 IST after the market close:
1. Run the qualification protocol:
   ```bash
   .venv/bin/python -c "
   from trading.observation.session_ledger import SessionEvidenceLedger
   ledger = SessionEvidenceLedger()
   print('Summary:', ledger.compute_sustained_reliability().as_dict())
   "
   ```
2. Verify:
   - Full 375 bars collected across the 5 universe symbols ($75 \times 5 = 375$).
   - Session qualification status transitions to `QUALIFIED`.
   - Consecutive qualified streak increments by 1.
   - Evidence artifacts are hashed and recorded in `paper/sessions/session_evidence_ledger.jsonl`.
3. Transition Incident `INC-20261028-UPSTOX-IP-001` to `CLOSED`.

---

## 3. Strict Safety Protocol
- `STOCK_BOT_LIVE_BROKER_ENABLED=false` must remain strictly enforced at all times.
- Under zero circumstances may live orders be placed or simulated data substituted for live market data.
- Three consecutive fully qualified genuine sessions are required before sustained qualification can be achieved.

