# Sustained Operational Reliability Report

**Evaluation Date:** 2026-11-01 (Post-Integrity Audit)  
**Audit Standard:** [Controlled Observation Qualification Protocol v1.0.0](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/CONTROLLED_OBSERVATION_QUALIFICATION_PROTOCOL.md)  
**Audit Reference:** [Qualification Ledger Integrity Independent Audit](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/QUALIFICATION_LEDGER_INTEGRITY_AUDIT.md)  
**Ledger Baseline:** [Session Evidence Ledger](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/SESSION_EVIDENCE_LEDGER.md)  
**Repository Branch:** `feat/module1-paper-evidence-integrity`  
**Git HEAD Commit:** `5f3070a883aa1b1f75a0160c567f3e9be2394bcf`  
**Overall Sustained Qualification Verdict:** **`BLOCKED (SUSTAINED QUALIFICATION IN PROGRESS)`**  
**Current Consecutive Qualification Streak:** **`0 / 3 Sessions`**  
**Longest Historical Streak:** **`1 Consecutive Session`**  
**Remaining Consecutive Qualified Sessions Needed:** **`3`**

---

## 1. Executive Summary & Sustained Qualification Status

Under the multi-session qualification protocol, a minimum of **3 consecutive genuine NSE trading sessions** must satisfy all 15 operational observation dimensions and 9 fail-closed gates without interruption.

Following the independent ledger integrity audit:
- **Total Attempted Sessions ($n$):** 3 (`SESSION-20261027-STAGE-B`, `STAGE_B_OBS_20261028_035459`, `SESSION-20261029-STAGE-B`)
- **Pending Execution Sessions:** 1 (`SESSION-20261102-STAGE-B`, scheduled for Monday, Nov 2; excluded from $n$)
- **Qualified Sessions ($k$):** 1 (Session 1 on 2026-10-27)
- **Incomplete Sessions:** 1 (Session 2 on 2026-10-28; 3.59s spot check, 10 bars observed [2.67% completeness])
- **Blocked Sessions:** 1 (Session 3 on 2026-10-29; preflight blocked by Upstox static IP allowlist `UDAPI1221`)
- **Failed Sessions:** 0
- **Live Broker Orders Submitted:** **0 (Verified across all runs)**
- **Current Consecutive Streak:** **0** (Broken by Session 2 `INCOMPLETE` and Session 3 `BLOCKED`)
- **Longest Historical Streak:** **1** (Session 1)
- **Remaining Consecutive Qualified Sessions Needed:** **3**

> [!WARNING]
> **Qualification Verdict: BLOCKED (IN PROGRESS)**  
> Sustained qualification is **not yet achieved**. Session 2 was an incomplete mid-day spot check ($2.67\%$ bars), Session 3 halted during preflight due to Upstox static IP restrictions (`UDAPI1221`), and Session 4 is pending execution for Monday. In accordance with strict fail-closed governance, the qualification streak was reset to 0. Achieving sustained qualification requires **3 consecutive qualified sessions** starting from the next operational live trading day once IP allowlisting is completed.

---

## 2. Streak Policy & Consecutiveness Semantics

The qualification standard mandates rigorous consecutive-day streak tracking:
1. **Reset on Blocker / Failure:** Any genuine trading day where preflight fails closed (`BLOCKED`), runtime errors occur (`FAILED`), or incomplete data is collected (`INCOMPLETE`) **resets the consecutive qualification streak to 0**. A continuous 3-session streak cannot bridge over an unoperated or truncated trading day.
2. **Partial / Mid-Day Sessions:** A session receiving $<95\%$ of required bars is classified as `INCOMPLETE` and resets the streak. (Session 2 was a 3.59s spot check recording 10 bars, resetting the streak to 0).
3. **Pending Future Sessions Excluded:** Scheduled future sessions (`PENDING_EXECUTION`) are excluded from attempted denominators ($n$) and do not reset or advance the streak until executed.
4. **Non-Trading Days Excluded:** Exchange holidays and weekends do not enter the denominator and do not reset the streak.
5. **Denominator Integrity:** All attempted sessions are preserved in the historical denominator ($n=3$) to prevent survivorship bias.

---

## 3. Quantitative Cross-Session Reliability Metrics

All proportional reliability metrics are evaluated over the $n=3$ attempted sessions with explicit numerators and denominators. Two-sided 95% confidence intervals are computed using the **Wilson Score Interval** with exact $z = 1.959963984540054$:

$$\text{Center} = \frac{\hat{p} + \frac{z^2}{2n}}{1 + \frac{z^2}{n}}, \quad \text{Spread} = \frac{z}{1 + \frac{z^2}{n}} \sqrt{\frac{\hat{p}(1 - \hat{p})}{n} + \frac{z^2}{4n^2}}$$

| Operational Metric | Level & Category | Numerator ($k$) / Denominator ($n$) | Point Estimate ($\hat{p}$) | Wilson 95% Confidence Interval | Required Threshold | Operational Status |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **Session Qualification Rate** | Session / GOVERNANCE | 1 / 3 Attempted Sessions | $33.33\%$ | $[6.15\%, 79.23\%]$ | $100.0\%$ | **BLOCKED** |
| **Market Bar Completeness** | Event / DATA_INGESTION | 385 / 1,125 Expected Bars | $34.22\%$ | $[31.51\%, 37.04\%]$ | $\ge 95.0\%$ | **FAIL** |
| **Risk Preflight Success Rate** | Session / RISK_GOVERNANCE | 2 / 3 Session Probes | $66.67\%$ | $[20.77\%, 93.85\%]$ | $100.0\%$ | **BLOCKED** |
| **Feed Continuity Rate** | Session / DATA_INGESTION | 2 / 3 Attempted Sessions | $66.67\%$ | $[20.77\%, 93.85\%]$ | $100.0\%$ | **BLOCKED** |
| **Timestamp Integrity Rate** | Session / DATA_INGESTION | 3 / 3 Attempted Sessions | $100.00\%$ | $[43.85\%, 100.00\%]$ | $100.0\%$ | **PASS** |
| **Decision Pipeline Uptime** | Session / EXECUTION | 3 / 3 Attempted Sessions | $100.00\%$ | $[43.85\%, 100.00\%]$ | $100.0\%$ | **PASS** |
| **Portfolio Accounting Integrity** | Session / ACCOUNTING | 3 / 3 Attempted Sessions | $100.00\%$ | $[43.85\%, 100.00\%]$ | $100.0\%$ | **PASS** |
| **Broker Order Containment** | Session / SAFETY | 3 / 3 Observed Sessions (0 Orders) | $100.00\%$ | $[43.85\%, 100.00\%]$ | $100.0\%$ | **PASS** |
| **Consecutive Qualification Streak**| Sequence / GOVERNANCE | 0 / 3 Consecutive Sessions | `0 / 3` | *None (Sequence Property)* | 3 Consecutive | **FAIL (STREAK: 0)** |

### Statistical Uncertainty and Finite Sample Notes
- **Binomial vs. Sequence Metrics:** The consecutive qualification streak is a sequence property of an ordered Markov process, not an i.i.d. Bernoulli trial. Binomial confidence intervals are not calculated or displayed for streaks.
- **Finite Sample Size Uncertainty ($n=3$):** For metrics with $3/3$ successes (Timestamp Integrity, Pipeline Uptime, Portfolio Accounting, Broker Order Containment), the point estimate is $100.00\%$, but the 95% Wilson confidence lower bound is **$43.85\%$**. A sample of $n=3$ observations has high statistical uncertainty and **does not establish $100\%$ long-term operational reliability**.
- **Broker Order Containment:** Evaluated as the proportion of observed sessions with zero live broker orders ($3/3 = 100.00\%$), rather than reporting an undefined $0/0$ orders ratio.
- **Market Bar Completeness:** Event-level metric across all 1,125 expected 5-minute bars in the 3 attempted sessions:
  - Session 1: 375 bars received / 375 expected ($100.00\%$).
  - Session 2: 10 bars received / 375 expected ($2.67\%$).
  - Session 3: 0 bars received / 375 expected ($0.00\%$, preflight blocked).
  - Sum: $385 / 1125 = 34.22\%$, Wilson 95% CI: $[31.51\%, 37.04\%]$.

---

## 4. Verification of Non-Negotiable Safety Invariants

The four cardinal safety rules governing STOCK_BOT were strictly audited:

1. **`STOCK_BOT_LIVE_BROKER_ENABLED=false`:**  
   Verified across environment, configuration, and runtime snapshot. Live broker order dispatch is physically decoupled in code.
2. **`authority="OBSERVATION_ONLY"`:**  
   Verified across Desktop API, UI header, and all cycle state machines. Zero live broker endpoints were invoked.
3. **`RiskConfig(allow_resize=False)`:**  
   Position sizing is strictly frozen. No dynamic scaling or leverage expansion was permitted.
4. **`P4_FINAL_OUT_OF_SAMPLE_HOLDOUT` (`2026-09-16` to `2026-10-24`):**  
   Verified as **`SEALED_PRISTINE`**. Neither the evaluation protocol, session ledger, nor desktop server accessed or queried holdout records.

---

## 5. Forward Remediation & Qualification Path

To resume observation and achieve full Sustained Operational Reliability Qualification:

```mermaid
flowchart LR
    A[Step 1: Host Egress IP 49.36.185.1] --> B[Step 2: Allowlist in Upstox Console]
    B --> C[Step 3: Preflight Pass HTTP 200]
    C --> D[Step 4: Execute 3 Consecutive Sessions]
    D --> E[Step 5: Sustained Qualification Achieved]
```

1. **Step 1 — Register Static IP:**  
   Host public egress IP `49.36.185.1` must be added to the IP allowlist in the [Upstox Developer Console](https://account.upstox.com/developer/apps).
2. **Step 2 — Verify Preflight Readiness:**  
   Run `.venv/bin/python3 scripts/preflight_session_readiness.py --json` outside network sandbox isolation to confirm HTTP 200 pass status.
3. **Step 3 — Execute 3 Consecutive Full NSE Trading Sessions:**  
   On genuine NSE trading days (Monday through Wednesday, 09:15 to 15:30 IST), execute Stage B live observation runs across all 75 5-minute bars per day.
4. **Step 4 — Qualify Streak:**  
   Achieve 3 consecutive qualified sessions without blockers or interruptions to satisfy sustained qualification.
