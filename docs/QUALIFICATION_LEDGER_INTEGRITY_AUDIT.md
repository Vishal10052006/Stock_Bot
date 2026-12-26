# STOCK_BOT — Qualification Ledger Integrity & Session Eligibility Independent Audit

**Audit Date:** Sunday, November 1, 2026  
**Auditor:** Independent Quantitative Operations Auditor  
**Repository:** `~/STOCK_MODEL/Stock_Bot`  
**Git Branch:** `feat/module1-paper-evidence-integrity`  
**HEAD Commit:** `5f3070a883aa1b1f75a0160c567f3e9be2394bcf`  
**Status:** COMPLETE & RECONCILED  

---

## 1. Executive Summary & Audit Baseline

This independent audit evaluated the historical qualification evidence, session eligibility accounting, streak semantics, and mathematical consistency of the STOCK_BOT Sustained Controlled Observation Qualification Engine.

Prior to this audit, the session ledger reported 2 qualified sessions, 2 blocked sessions, and a longest streak of 2. An inspection of raw evidence artifacts revealed two material accounting discrepancies:
1. **Session 2 (`STAGE_B_OBS_20261028_035459`):** Seeded historically as a full 375-bar `QUALIFIED` session. The raw execution logs and observation summaries prove it was in fact a **3.59-second mid-day spot check** executing only 2 cycles and recording 10 bars total ($2.67\%$ data completeness). Under qualification protocol Gate 5, partial sessions ($< 95\%$ bars) cannot qualify and must be classified as **`INCOMPLETE`**. Under streak accounting policy, an incomplete session breaks and resets the consecutive qualification streak to **`0`**.
2. **Session 4 (`SESSION-20261102-STAGE-B`):** Recorded historically as `BLOCKED` on Sunday, November 1, 2026. However, Monday, November 2 is a future scheduled trading day. Preflight readiness was tested on a weekend when markets were closed and static IP remediation remained pending. Future sessions cannot be counted as attempted ($n$) or used to penalize operational qualification rates before market open. Session 4 is reclassified as **`PENDING_EXECUTION`** and excluded from all attempted session denominators.

### Summary of Reconciled Qualification Metrics

| Metric | Prior Seeded Value | Audited & Corrected Value | Delta / Note |
| :--- | :--- | :--- | :--- |
| **Total Attempted Sessions ($n$)** | 4 | **3** | Session 4 excluded (pending Monday execution) |
| **Qualified Sessions ($k$)** | 2 | **1** | Session 1 qualified; Session 2 reclassified as `INCOMPLETE` |
| **Incomplete Sessions** | 0 | **1** | Session 2 (3.59s spot check, 10 bars observed) |
| **Blocked Sessions** | 2 | **1** | Session 3 blocked by Upstox static IP `UDAPI1221` |
| **Failed Sessions** | 0 | **0** | Zero unhandled crashes or integrity violations |
| **Pending Execution Sessions** | 0 | **1** | Session 4 (scheduled for Monday, Nov 2, 2026) |
| **Current Consecutive Streak** | 0 | **0** | Reset by Session 2 (`INCOMPLETE`) and Session 3 (`BLOCKED`) |
| **Longest Consecutive Streak** | 2 | **1** | Session 1 only |
| **Target Consecutive Streak** | 3 | **3** | Required for sustained qualification |
| **Remaining Qualified Sessions Needed** | 3 | **3** | 3 consecutive qualified sessions required |
| **Session Qualification Rate** | 50.00% (2/4) | **33.33% (1/3)** | Wilson 95% CI: $[6.15\%, 79.23\%]$ |
| **Market Bar Completeness** | 50.00% (750/1500) | **34.22% (385/1125)** | Wilson 95% CI: $[31.51\%, 37.05\%]$ |
| **Risk Preflight Success Rate** | 50.00% (2/4) | **66.67% (2/3)** | Wilson 95% CI: $[20.77\%, 93.85\%]$ |
| **Feed Continuity Rate** | 50.00% (2/4) | **66.67% (2/3)** | Wilson 95% CI: $[20.77\%, 93.85\%]$ |
| **Timestamp Integrity Rate** | 100.00% (4/4) | **100.00% (3/3)** | Wilson 95% CI: $[43.85\%, 100.00\%]$ |
| **Decision Pipeline Uptime** | 100.00% | **100.00%** | Zero pipeline processing failures |
| **Portfolio Reconciliation** | 100.00% | **100.00%** | Cash conservation verified, discrepancy = ₹0.00 |
| **Overall Operational Verdict** | `BLOCKED` | **`BLOCKED (SUSTAINED QUALIFICATION IN PROGRESS)`** | Upstox static IP allowlist pending |

---

## 2. Deep Audit: Session 2 (`STAGE_B_OBS_20261028_035459`)

### Raw Evidence Examination
The raw evidence files were inspected directly from disk:
- [stage_b_observation_summary.json](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/STAGE_B_LIVE_OBSERVATION/stage_b_observation_summary.json)
- [stage_b_live_observation_evidence.json](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/STAGE_B_LIVE_OBSERVATION/stage_b_live_observation_evidence.json)
- [stage_b_live_feed_telemetry.json](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/STAGE_B_LIVE_OBSERVATION/stage_b_live_feed_telemetry.json)

```json
{
  "session_id": "STAGE_B_OBS_20261028_035459",
  "timestamp_start": "2026-10-28T03:54:59.048767+00:00",
  "timestamp_end": "2026-10-28T03:55:02.637414+00:00",
  "cycles_executed": 2,
  "symbols_tracked": ["RELIANCE", "TCS", "INFY", "HDFCBANK", "ICICIBANK"],
  "total_candles_observed": 10,
  "execution_duration_seconds": 3.588647
}
```

### Forensic Findings
1. **Start & End Timestamps:**
   - Observation started: `2026-10-28T03:54:59.048767Z` (`09:24:59 IST`).
   - Observation ended: `2026-10-28T03:55:02.637414Z` (`09:25:02 IST`).
   - Total duration: **3.59 seconds**.
2. **Pre-Market Ingestion:**
   - The session did not begin before market open (09:15 IST). It was initiated at 09:24:59 IST.
3. **Bar Volume & Coverage:**
   - Total expected bars for a full trading session: $75 \text{ bars/symbol} \times 5 \text{ symbols} = 375 \text{ bars}$.
   - Total bars observed: 2 candle cycles across 5 symbols = **10 bars**.
   - Completeness: $\frac{10}{375} = 2.67\%$.
4. **Live vs. Retrospective Data:**
   - The 2 cycles captured 1 finalized bar (09:15–09:20) and 1 forming bar (09:20–09:25). The data was received live from Upstox, but the observation process was halted immediately after 2 cycles.
5. **Eligibility Classification:**
   - Under Gate 5 of the Controlled Observation Qualification Protocol, a session requires $\ge 95\%$ bar reconciliation ($356/375$ bars) to be eligible for `QUALIFIED` status.
   - An intentional or truncated run with $>0$ bars but $<95\%$ bars is classified as **`INCOMPLETE`**.
   - **Audited Verdict:** Session 2 is reclassified from `QUALIFIED` to **`INCOMPLETE`**.
6. **Streak Accounting Impact:**
   - Qualification policy rule 2 states: *Any attempted observation session that is incomplete breaks and resets the consecutive qualification streak to 0.*
   - Therefore, Session 2 breaks the streak started in Session 1, resetting the streak to **0**. Longest streak remains 1.

---

## 3. Deep Audit: Session 4 (`SESSION-20261102-STAGE-B`)

### Context and Execution State
- **Audit Date:** Sunday, November 1, 2026.
- **Session Target Date:** Monday, November 2, 2026.
- **Readiness Probe:** `scripts/preflight_session_readiness.py` was executed on Sunday, Nov 1 at 13:14 IST as part of deployment preparation.
- **Probe Findings:**
  - Upstox API returned HTTP 401 with code `UDAPI1221` (static IP allowlist restriction).
  - Indian equity markets were closed (Sunday).
  - The trading session had not yet commenced.

### Forensic Findings & Ledger Semantics
1. **Future Session Exemption:**
   - A readiness check conducted on a weekend prior to market open does not constitute a trading session execution.
   - Counting Session 4 as `BLOCKED` in historical statistics penalized the operational qualification denominator prior to the session date.
2. **Classification:**
   - Reclassified from `BLOCKED` to **`PENDING_EXECUTION`**.
3. **Denominator Exclusion:**
   - Denominator $n$ must reflect *attempted genuine trading sessions*.
   - `PENDING_EXECUTION` sessions are excluded from $n$, bar completeness denominators, and preflight denominators.
4. **Streak Accounting Impact:**
   - `PENDING_EXECUTION` sessions do not advance or reset consecutive streaks.

---

## 4. Re-reconciliation of All Four Sessions

```mermaid
flowchart LR
    S1["Session 1 (Oct 27)<br/>375/375 bars<br/>QUALIFIED<br/>Streak: 1"] --> S2["Session 2 (Oct 28)<br/>10/375 bars (3.59s)<br/>INCOMPLETE<br/>Streak: 0"]
    S2 --> S3["Session 3 (Oct 29)<br/>0/375 bars (UDAPI1221)<br/>BLOCKED<br/>Streak: 0"]
    S3 -.-> S4["Session 4 (Nov 2)<br/>Monday Scheduled<br/>PENDING_EXECUTION<br/>Excluded from n"]
```

### Chronological Session Ledger Summary

| Dimension | Session 1 (`SESSION-20261027-STAGE-B`) | Session 2 (`STAGE_B_OBS_20261028_035459`) | Session 3 (`SESSION-20261029-STAGE-B`) | Session 4 (`SESSION-20261102-STAGE-B`) |
| :--- | :--- | :--- | :--- | :--- |
| **Date** | 2026-10-27 (Tue) | 2026-10-28 (Wed) | 2026-10-29 (Thu) | 2026-11-02 (Mon) |
| **Type** | Full Trading Session | Mid-Day Spot Check (3.59s) | Full Trading Session | Scheduled Session |
| **Preflight** | Passed (True) | Passed (True) | Blocked (UDAPI1221) | Weekend Probe (UDAPI1221) |
| **Risk Context** | Passed (True) | Passed (True) | Blocked (UDAPI1221) | Blocked (UDAPI1221) |
| **Bars Expected** | 375 | 375 | 375 | 375 |
| **Bars Received** | 375 | 10 | 0 | 0 |
| **Completeness** | 100.0% | 2.67% | 0.0% | 0.0% |
| **Discrepancy** | ₹0.00 | ₹0.00 | ₹0.00 | ₹0.00 |
| **Live Orders** | 0 | 0 | 0 | 0 |
| **Status** | **`QUALIFIED`** | **`INCOMPLETE`** | **`BLOCKED`** | **`PENDING_EXECUTION`** |
| **Streak After** | **1** | **0 (Reset)** | **0** | **0 (Unchanged)** |
| **Included in $n$** | Yes | Yes | Yes | **No (Excluded)** |

---

## 5. Mathematical Re-Derivation of Sustained Reliability Metrics

All metrics are evaluated over the $n = 3$ attempted trading sessions using the Wilson score 95% confidence interval formula:

$$p = \frac{k}{n}, \quad \text{Center} = \frac{p + \frac{z^2}{2n}}{1 + \frac{z^2}{n}}, \quad \text{Spread} = \frac{z}{1 + \frac{z^2}{n}} \sqrt{\frac{p(1 - p)}{n} + \frac{z^2}{4n^2}}$$

where $z = 1.95996$ (95% two-sided normal quantile).

### 1. Session Qualification Rate
- $k = 1$ qualified, $n = 3$ attempted.
- Point Estimate: $\frac{1}{3} = 33.33\%$.
- Wilson 95% Confidence Interval: $[6.15\%, 79.23\%]$.
- Threshold: $100.0\%$.
- Status: **`FAIL`** (Sustained qualification incomplete).

### 2. Market Bar Completeness
- $k = 375 + 10 + 0 = 385$ bars received.
- $n = 375 \times 3 = 1125$ expected bars.
- Point Estimate: $\frac{385}{1125} = 34.22\%$.
- Wilson 95% Confidence Interval: $[31.51\%, 37.05\%]$.
- Threshold: $95.0\%$.
- Status: **`FAIL`** (Deficit due to Session 2 spot check and Session 3 blocker).

### 3. Risk Preflight Success Rate
- $k = 2$ passed (Sessions 1 and 2), $n = 3$ attempted.
- Point Estimate: $\frac{2}{3} = 66.67\%$.
- Wilson 95% Confidence Interval: $[20.77\%, 93.85\%]$.
- Threshold: $100.0\%$.
- Status: **`FAIL`** (Session 3 blocked by Upstox static IP allowlist).

### 4. Feed Continuity Rate
- $k = 2$ passed, $n = 3$ attempted.
- Point Estimate: $\frac{2}{3} = 66.67\%$.
- Wilson 95% Confidence Interval: $[20.77\%, 93.85\%]$.
- Threshold: $100.0\%$.
- Status: **`FAIL`**.

### 5. Timestamp Integrity Rate
- $k = 3$ passed, $n = 3$ attempted.
- Point Estimate: $\frac{3}{3} = 100.00\%$.
- Wilson 95% Confidence Interval: $[43.85\%, 100.00\%]$.
- Threshold: $100.0\%$.
- Status: **`PASS`**.

### 6. Decision Pipeline Uptime
- Pipeline Failures: 0.
- Point Estimate: $100.00\%$.
- Threshold: $100.0\%$.
- Status: **`PASS`**.

### 7. Portfolio Reconciliation Integrity
- Reconciled Sessions: $3/3$ ($100.00\%$). Cash discrepancy = ₹0.00.
- Wilson 95% Confidence Interval: $[43.85\%, 100.00\%]$.
- Threshold: $100.0\%$.
- Status: **`PASS`**.

### 8. Consecutive Qualification Streak
- Current Consecutive Streak: **0 / 3**.
- Longest Streak: **1**.
- Threshold: 3 consecutive qualified sessions.
- Status: **`FAIL`** (3 remaining consecutive sessions required).

---

## 6. Static-IP Remediation & Readiness Status

### Incident Profile
- **Incident ID:** `INC-20261028-UPSTOX-IP-001`
- **Component:** Upstox Risk-Context Client (`trading/live/upstox_risk_context.py`)
- **Root Cause:** Upstox API error `UDAPI1221`: The API requested is restricted to configured static IPs.
- **Discovered Host Public Egress IP:** `49.36.185.1`

### Operator Remediation Protocol
1. Log in to [Upstox Developer Console](https://account.upstox.com/developer/apps).
2. Select the active API application configured for STOCK_BOT.
3. Add the host public egress IP `49.36.185.1` to the **App Static IP Allowlist**.
4. Save the configuration.
5. Re-run session readiness verification:
   ```bash
   .venv/bin/python3 scripts/preflight_session_readiness.py --json
   ```
6. Verify preflight reports `"risk_context_passed": true` and HTTP 200 response from Upstox.

---

## 7. Safety Governance Verification

The audit inspected all active execution safety invariants:
1. **Live Broker Orders:** Verified **0 live broker orders** executed, submitted, or scheduled.
2. **Live Execution Lock:** `STOCK_BOT_LIVE_BROKER_ENABLED=false` remains strictly enforced.
3. **Risk Sizing Freezing:** Verified `RiskConfig(allow_resize=False)` cannot be altered dynamically.
4. **Holdout Dataset Integrity:** Verified `P4_FINAL_OUT_OF_SAMPLE_HOLDOUT=SEALED_PRISTINE` remains untouched and unqueried.

---

## 8. Audit Verdict & Sign-Off

**AUDIT VERDICT: PASSED WITH QUALIFICATION ADJUSTMENTS**

The qualification ledger semantics, session accounting, and streak calculations have been reconciled to conform with strict quantitative operations audit standards. Session 2 is correctly recorded as `INCOMPLETE`, Session 4 is correctly isolated as `PENDING_EXECUTION`, and all Wilson 95% confidence intervals reflect exact denominators. Sustained qualification remains **`BLOCKED`** pending static-IP remediation and 3 consecutive genuine NSE qualified trading sessions.
