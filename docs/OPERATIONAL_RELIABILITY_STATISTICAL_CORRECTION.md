# STOCK_BOT — Operational Reliability Statistics Correction Independent Audit

**Audit Date:** Sunday, November 1, 2026  
**Auditor:** Independent Quantitative Statistics Auditor  
**Repository:** `~/STOCK_MODEL/Stock_Bot`  
**Git Branch:** `feat/module1-paper-evidence-integrity`  
**HEAD Commit:** `5f3070a883aa1b1f75a0160c567f3e9be2394bcf`  
**Audit Scope:** Statistical Formulations, Wilson Score Confidence Intervals, Streak Semantics, Denominator Integrity, and Dashboard/API Synchronization  
**Final Audit Verdict:** **`BLOCKED (SUSTAINED QUALIFICATION IN PROGRESS)`**  

---

## 1. Executive Summary & Audit Baseline

This independent quantitative statistics audit reviewed and corrected all mathematical calculations, binomial confidence intervals, and statistical presentations across the sustained operational reliability reports, desktop read models, and REST API endpoints.

### Verified Audit Baseline
- **Attempted Sessions ($n$):** **`3`** (`SESSION-20261027-STAGE-B`, `STAGE_B_OBS_20261028_035459`, `SESSION-20261029-STAGE-B`)
- **Pending Execution Sessions:** **`1`** (`SESSION-20261102-STAGE-B`, scheduled for Monday, Nov 2; excluded from attempted $n$)
- **Qualified Sessions ($k$):** **`1`** (Session 1 on 2026-10-27)
- **Incomplete Sessions:** **`1`** (Session 2 on 2026-10-28; 3.59s spot check, 10/375 bars [2.67% completeness])
- **Blocked Sessions:** **`1`** (Session 3 on 2026-10-29; Upstox static-IP restriction `UDAPI1221`)
- **Failed Sessions:** **`0`**
- **Current Consecutive Streak:** **`0`** (Broken by Session 2 `INCOMPLETE` and Session 3 `BLOCKED`)
- **Longest Historical Streak:** **`1`** (Session 1)
- **Required Consecutive Streak:** **`3`**
- **Remaining Qualified Sessions Needed:** **`3`**

---

## 2. Wilson Score 95% Confidence Interval Verification

### Mathematical Formulation
Proportions $\hat{p} = \frac{k}{n}$ derived from finite observation windows are subject to sampling uncertainty. We employ the standard two-sided **Wilson Score Interval** with exact standard normal quantile:

$$z = 1.959963984540054 \quad (\text{for } 95\% \text{ two-sided confidence})$$

$$\text{Denominator} = 1 + \frac{z^2}{n}$$

$$\text{Center} = \frac{\hat{p} + \frac{z^2}{2n}}{1 + \frac{z^2}{n}}$$

$$\text{Spread} = \frac{z}{1 + \frac{z^2}{n}} \sqrt{\frac{\hat{p}(1 - \hat{p})}{n} + \frac{z^2}{4n^2}}$$

$$\text{Lower Bound} = \max\left(0.0, \text{Center} - \text{Spread}\right)$$

$$\text{Upper Bound} = \min\left(1.0, \text{Center} + \text{Spread}\right)$$

### Verification of Required Audit Cases

| Case ($k / n$) | Description | Point Estimate ($\hat{p}$) | Audited Wilson 95% CI | Statistical Findings & Audit Directives |
| :---: | :--- | :---: | :---: | :--- |
| **$0 / 3$** | Zero successes in 3 trials | $0.00\%$ | $[0.00\%, 56.15\%]$ | Upper bound reaches $56.15\%$, reflecting substantial uncertainty from small $n$. |
| **$1 / 3$** | 1 success in 3 trials (e.g. Session Qual) | $33.33\%$ | $[6.15\%, 79.23\%]$ | True proportion may plausibly lie between $6.15\%$ and $79.23\%$. |
| **$2 / 3$** | 2 successes in 3 trials (e.g. Preflight) | $66.67\%$ | $[20.77\%, 93.85\%]$ | Lower bound is $20.77\%$; upper bound is $93.85\%$. |
| **$3 / 3$** | 3 successes in 3 trials (e.g. Pipeline Uptime) | $100.00\%$ | **$[43.85\%, 100.00\%]$** | **CRITICAL CORRECTION:** Prior reports hardcoded $[100\%, 100\%]$. With $n=3$, the true reliability lower bound is $43.85\%$. Zero evidence exists to assert $100\%$ long-term certainty. |
| **$0 / 0$** | Empty / unattempted trials | *Undefined* | **`(None, None)`** | **CRITICAL CORRECTION:** Proportions with $n=0$ are undefined. Returning `(0.0, 0.0)` or `(100.0, 100.0)` is statistically invalid. System now returns `(None, None)` and reports `N/A (Undefined)`. |
| **$750 / 1,125$** | Historical 2-session bar baseline | $66.67\%$ | $[63.86\%, 69.36\%]$ | Large-sample convergence across 1,125 expected bars. |
| **$385 / 1,125$** | Reconciled 3-session bar completeness | $34.22\%$ | $[31.51\%, 37.04\%]$ | Narrow interval ($5.53\%$ width) reflecting large event sample size $n=1125$. |

---

## 3. Consecutive Streak Semantics & Sequence Properties

### Sequence Property vs. Binomial Proportion
A consecutive qualification streak is a **sequence property of an ordered Markovian process**, not an independent identically distributed (i.i.d.) binomial proportion.
- Treating a streak of $0/3$ as $0.0\%$ with a binomial confidence interval of $[0.0\%, 100.0\%]$ conflated run-length criteria with Bernoulli success rates.
- **Audit Correction:** The consecutive qualification streak is now reported strictly as discrete sequence parameters:
  - **Current Consecutive Streak:** `0`
  - **Longest Historical Streak:** `1`
  - **Target Consecutive Sessions Required:** `3`
  - **Remaining Qualified Sessions Needed:** `3`
  - **Confidence Interval:** **`None`** (`— (Sequence Metric)` rendered in UI and API).

---

## 4. Metric Denominator Audit & Granularity Separation

The audit reconciled the mathematical definitions and explicit denominators for all 8 operational reliability metrics:

### 4.1 Granular Denominator Classification

```mermaid
flowchart TD
    subgraph SessionLevel["Session-Level Denominators (n = 3 Attempted Sessions)"]
        M1["Session Qualification Rate (1/3)"]
        M3["Risk Preflight Success Rate (2/3)"]
        M4["Feed Continuity Rate (2/3)"]
        M5["Timestamp Integrity Rate (3/3)"]
        M6["Decision Pipeline Uptime (3/3)"]
        M7["Portfolio Reconciliation Integrity (3/3)"]
        M8["Broker Order Containment (3/3)"]
    end
    subgraph EventLevel["Event-Level Denominators (n = 1,125 5-Minute Bars)"]
        M2["Market Bar Completeness (385/1,125)"]
    end
    subgraph SequenceLevel["Sequence Metric (No Binomial CI)"]
        M9["Consecutive Qualification Streak (0/3 Consecutive)"]
    end
```

### 4.2 Comprehensive Metric Audit Ledger

| # | Metric Name | Level | Numerator ($k$) | Denominator ($n$) | Point Estimate ($\hat{p}$) | Wilson 95% Confidence Interval | Required Threshold | Operational Verdict |
| :-: | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **1** | **Session Qualification Rate** | Session | 1.0 (Session 1) | 3.0 Attempted Sessions | $33.33\%$ | $[6.15\%, 79.23\%]$ | $100.0\%$ | **BLOCKED** |
| **2** | **Market Bar Completeness** | Event | 385.0 Bars Received | 1,125.0 Expected Bars | $34.22\%$ | $[31.51\%, 37.04\%]$ | $\ge 95.0\%$ | **FAIL** |
| **3** | **Risk Preflight Success Rate** | Session | 2.0 Passed Probes | 3.0 Attempted Sessions | $66.67\%$ | $[20.77\%, 93.85\%]$ | $100.0\%$ | **BLOCKED** |
| **4** | **Feed Continuity Rate** | Session | 2.0 Cont. Sessions | 3.0 Attempted Sessions | $66.67\%$ | $[20.77\%, 93.85\%]$ | $100.0\%$ | **BLOCKED** |
| **5** | **Timestamp Integrity Rate** | Session | 3.0 Valid Sessions | 3.0 Attempted Sessions | $100.00\%$ | $[43.85\%, 100.00\%]$ | $100.0\%$ | **PASS** |
| **6** | **Decision Pipeline Uptime** | Session | 3.0 Zero-Crash Sessions | 3.0 Attempted Sessions | $100.00\%$ | $[43.85\%, 100.00\%]$ | $100.0\%$ | **PASS** |
| **7** | **Portfolio Accounting Integrity** | Session | 3.0 Reconciled Sessions | 3.0 Attempted Sessions | $100.00\%$ | $[43.85\%, 100.00\%]$ | $100.0\%$ | **PASS** |
| **8** | **Broker Order Containment** | Session | 3.0 Contained Sessions | 3.0 Attempted Sessions | $100.00\%$ | $[43.85\%, 100.00\%]$ | $100.0\%$ | **PASS** |
| **9** | **Consecutive Qualification Streak**| Sequence| 0 Qualified | 3 Required Streak | `0 / 3` | *None (Sequence Property)*| `3 Consecutive` | **FAIL (STREAK: 0)**|

### 4.3 Broker Order Containment Audit
- **Prior Flaw:** The prior markdown report listed `0 / 0 Orders (4/4)` as a proportion, which is mathematically invalid ($0/0$).
- **Audit Correction:** We define an explicit session-level safety metric:
  $$\text{Broker Order Containment} = \frac{\text{Sessions with 0 Live Broker Orders Dispatched}}{\text{Total Attempted Sessions}} = \frac{3}{3} = 100.00\%$$
- Wilson 95% Confidence Interval: $[43.85\%, 100.00\%]$.
- This correctly demonstrates that across 100% of attempted observation sessions, broker order containment was perfectly maintained under `STOCK_BOT_LIVE_BROKER_ENABLED=false`.

---

## 5. Dashboard and API Consistency Verification

The Desktop read models and REST API endpoints were verified for mathematical consistency:
- **`GET /api/observation/summary`:**
  - Returns `total_attempted_sessions = 3`, `total_qualified_sessions = 1`, `total_incomplete_sessions = 1`, `total_blocked_sessions = 1`, `total_pending_sessions = 1`.
  - All 8 proportional metrics include explicit `numerator`, `denominator`, and `confidence_interval_95` with `lower` and `upper` bounds.
  - `consecutive_qualification_streak` returns `"confidence_interval_95": null`.
- **`GET /api/observation/workspace`:**
  - Synchronized identically with summary endpoint; renders identical Wilson confidence intervals in the desktop UI.
- **`desktop/index.html` UI Rendering:**
  - Formats proportions with exact sample sizes (e.g. `100.0% (3/3)`).
  - Displays Wilson intervals as `[43.9%, 100.0%]`.
  - Displays sequence metrics as `0 / 3 Qualified Sessions` with `— (Sequence Metric)` in place of confidence intervals.
  - Handles undefined proportions ($0/0$) as `N/A (0/0 Undefined)`.

---

## 6. Verification of Safety Invariants

The four cardinal safety rules governing STOCK_BOT were strictly verified during this statistical audit:
1. **`STOCK_BOT_LIVE_BROKER_ENABLED=false`:**  
   Verified across runtime and configuration; 0 live broker orders executed, submitted, or queued.
2. **`authority="OBSERVATION_ONLY"`:**  
   Verified across Desktop API, UI header, and cycle execution state machines.
3. **`RiskConfig(allow_resize=False)`:**  
   Position sizing is strictly frozen. No dynamic resizing or leverage adjustment permitted.
4. **`P4_FINAL_OUT_OF_SAMPLE_HOLDOUT` (`2026-09-16` to `2026-10-24`):**  
   Verified as **`SEALED_PRISTINE`**. Holdout partition was never accessed or queried.

---

## 7. Automated Test Suite Verification

The following test suites were executed to verify mathematical correctness:

1. **Controlled Observation & Statistical Auditing Suite:**
   ```bash
   .venv/bin/pytest tests/observation/test_controlled_observation_qualification.py -v
   ```
   **26 / 26 PASSED** in 4.91s:
   - `test_wilson_score_interval_properties`: PASSED (bounds, symmetry, invalid/empty input handling).
   - `test_wilson_score_interval_audited_cases`: PASSED (0/3, 1/3, 2/3, 3/3, 0/0, 750/1125, 385/1125).
   - `test_streak_sequence_metric_no_wilson_interval`: PASSED (null confidence intervals).
   - `test_session_vs_event_denominator_semantics`: PASSED (session $n=3$ vs event $n=1125$).
   - `test_dashboard_and_api_statistical_consistency`: PASSED (summary and workspace alignment).
2. **Paper Trading Evidence & Review Bridge Suite:**
   ```bash
   .venv/bin/pytest tests/paper/test_paper_trading_evidence_engine.py tests/paper/test_desktop_review_paper_execution_bridge.py -v
   ```
   **29 / 29 PASSED** in 4.12s.
3. **Desktop Workspace Suite:**
   ```bash
   .venv/bin/pytest tests/desktop/test_stock_details_workspace.py tests/desktop/test_stock_details_symbol_switching_sync.py tests/desktop/test_dashboard_refresh_and_sidebar_stability.py -q
   ```
   **59 / 59 PASSED** in 10.59s.

---

## 8. Final Audit Verdict

**FINAL AUDIT VERDICT: `BLOCKED (SUSTAINED QUALIFICATION IN PROGRESS)`**

All statistical calculations, Wilson score confidence intervals, streak sequence semantics, and denominator granularities are verified and reconciled. Sustained operational reliability qualification remains **`BLOCKED`** pending Upstox static IP allowlist configuration (`UDAPI1221`) and 3 consecutive qualified live trading sessions.
