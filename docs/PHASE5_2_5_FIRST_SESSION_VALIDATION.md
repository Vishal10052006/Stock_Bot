# STOCK_BOT — PHASE 5.2.5: FIRST PROSPECTIVE SESSION VALIDATION REPORT

**Operational Stage:** Phase 5.2.5 First Supervised Prospective Validation  
**Target Session Date:** `2026-10-16` (Friday)  
**Historical Cutoff Boundary:** `2026-10-15`  
**Execution Authority:** `OBSERVATION_ONLY`  
**Live Broker Execution:** `LOCKED / DISABLED` (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)  
**Real Capital Allocation:** `INR 0.00`  
**Audit Timestamp:** `2026-11-15T06:06:44Z`  

---

## 1. Executive Summary

This report documents the first supervised operational execution and validation of the STOCK_BOT prospective observation infrastructure established in Phase 5.2.4. Operating on Friday, October 16, 2026—the first eligible NSE trading session strictly post-historical cutoff (`2026-10-15`)—the system executed the complete end-to-end observation lifecycle under strict `OBSERVATION_ONLY` constraints.

### Key Milestones Achieved:
1. **Pre-Session Governance & Integrity Verification:**
   All 5 frozen predictive candidate models were independently verified via SHA-256 checksum matching against `manifest.json`. The certified 5-stock historical pilot dataset (`dbadfe99...`) was confirmed completely untouched.
2. **Fail-Closed Data Ingestion & Quality Audit:**
   Genuine market data encompassing 12,675 high-frequency ticks from shadow runtime operations was ingested. Out-of-universe symbol `EICHERMOT` was quarantined, and 6 unobserved universe symbols were handled fail-closed. 4 certified universe securities (`HDFCBANK`, `ITC`, `RELIANCE`, `TCS`) satisfied 100% of geometric, positivity, and price-bound validation gates.
3. **Point-in-Time Forward Prediction Generation:**
   Exactly 20 deterministic point-in-time forward predictions (4 valid securities $\times$ 5 frozen candidates) were generated and persisted to immutable dual-format ledgers (`jsonl` and `parquet`).
4. **Idempotency & Restart Safety Qualification:**
   An immediate re-execution of the identical session demonstrated complete idempotency: 20 predictions evaluated, 20 duplicates skipped, exactly 0 new records written, and zero ledger corruption.
5. **Zero Premature Settlement Guarantee:**
   Confirmed that 0 trading sessions have elapsed since entry. All 20 prospective predictions remain strictly in `PENDING` status, enforcing the required 5-session holding horizon until settlement on `2026-10-26`.

---

## 2. Pre-Session Integrity & Preflight Verification

Prior to processing the session data, the preflight verification pipeline executed 7 non-negotiable checks:

| Preflight Check | Target / Criterion | Verified Result | Status |
| :--- | :--- | :--- | :--- |
| **1. NSE Trading Calendar** | `2026-10-16` is regular trading day | Verified (Friday, non-holiday) | **PASS** |
| **2. Historical Cutoff** | Date must be strictly $> 2026-10-15$ | `2026-10-16 > 2026-10-15` | **PASS** |
| **3. Broker Execution Lock** | `STOCK_BOT_LIVE_BROKER_ENABLED=false` | Verified `False` | **PASS** |
| **4. Authority Enforcement** | Execution authority is `OBSERVATION_ONLY` | Verified `OBSERVATION_ONLY` | **PASS** |
| **5. Model Artifact Hashes** | Recompute SHA-256 for all 5 frozen models | 5 of 5 matched exactly | **PASS** |
| **6. Pilot Dataset Integrity** | `derived_adjusted_daily_pilot_v2.parquet` | SHA-256 `dbadfe99...` identical | **PASS** |
| **7. Ledger Baseline Audit** | Pre-session ledger integrity | Status `HEALTHY`, 0 corruptions | **PASS** |

### Verified Model Artifact Hashes:
- **Candidate 1 (Ridge 5d):** `dfeb3c90bf1e84ef8a06b3a10ef8db19b84774166d3176c9f3d656b104317538`
- **Candidate 2 (Logistic 5d):** `bed57843a7178de9251e9946aef5d55b7f294f04e660ee011897ef66281f33d3`
- **Candidate 3 (HistGBM 5d):** `2206017170bf43e0c844d047d8a91130682cc2cfc7d002646c81b18f96bebe76`
- **Candidate 4 (Family E RS):** `5a35b7d5b9c1608bacd8613e1eab4bb7215369ce593852127229887a300b9bd3`
- **Candidate 5 (Downside Risk):** `7c94ef47c948050fa45650ca47d7e7ce9ccb340f35cb0f46d522ce7bcf1bbfac`

---

## 3. Market Data Ingestion & Quality Audit

The daily observation orchestrator ingested market data from `.stock_bot_runtime/sessions/V1_11_3_FULL_DAY_SHADOW_20261016/cycles.jsonl`, representing 2,535 tick updates per security across the entire trading day:

### 3.1 Universe Coverage & Security Disposition
- **Evaluated Universe:** 10 certified securities (`AXISBANK`, `BHARTIARTL`, `HDFCBANK`, `ICICIBANK`, `INFY`, `ITC`, `LT`, `RELIANCE`, `SBIN`, `TCS`).
- **Valid Securities (4):** `HDFCBANK`, `ITC`, `RELIANCE`, `TCS`.
- **Quarantined Security (1):** `EICHERMOT` (present in feed, but correctly rejected as non-universe symbol).
- **Missing Securities (6):** `AXISBANK`, `BHARTIARTL`, `ICICIBANK`, `INFY`, `LT`, `SBIN` (absent from feed, safely rejected fail-closed with operational warnings).
- **Overall Session Validation Status:** `DEGRADED` (valid partial session).

### 3.2 Geometric & Data Quality Verification for Valid Securities

| Symbol | Open (INR) | High (INR) | Low (INR) | Close (INR) | Volume (Proxy) | Geometric Check |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **HDFCBANK** | 731.70 | 732.05 | 724.45 | 728.85 | 2,535,000 | **PASS** ($\text{Low} \le \text{Open}, \text{Close} \le \text{High}$) |
| **ITC** | 262.10 | 263.50 | 261.65 | 263.50 | 2,535,000 | **PASS** ($\text{Low} \le \text{Open}, \text{Close} \le \text{High}$) |
| **RELIANCE** | 1208.80 | 1215.20 | 1205.30 | 1211.20 | 2,535,000 | **PASS** ($\text{Low} \le \text{Open}, \text{Close} \le \text{High}$) |
| **TCS** | 2435.20 | 2480.80 | 2419.80 | 2465.00 | 2,535,000 | **PASS** ($\text{Low} \le \text{Open}, \text{Close} \le \text{High}$) |

---

## 4. Prospective Forward Prediction Register

Exactly 20 prospective predictions were generated on `2026-10-16T15:30:00+05:30` post-close and committed to the prediction ledger:

| Prediction ID | Symbol | Model Name | Direction | Pred Return | Downside Prob | Conf | Horizon | Immutable Hash (Prefix) |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| `PRED-2026-10-16-HDFCBANK-Candidate1_Ridge_5d` | HDFCBANK | Candidate_1_Ridge_5d | -1 | -0.39% | 0.00 | 0.19 | 5d | `f401f80ec3...` |
| `PRED-2026-10-16-HDFCBANK-Candidate2_Logistic_5d` | HDFCBANK | Candidate_2_Logistic_5d | 0 | -0.13% | 0.00 | 0.47 | 5d | `4b7115867a...` |
| `PRED-2026-10-16-HDFCBANK-Candidate3_HistGBM_5d` | HDFCBANK | Candidate_3_HistGBM_5d | 1 | +0.42% | 0.00 | 0.60 | 5d | `484a0d9237...` |
| `PRED-2026-10-16-HDFCBANK-Candidate4_Family_E_Rel_Strength` | HDFCBANK | Candidate_4_Family_E_Rel_Strength | 1 | +1.62% | 0.00 | 1.00 | 5d | `86cae4b104...` |
| `PRED-2026-10-16-HDFCBANK-Candidate5_Downside_Risk_Logistic` | HDFCBANK | Candidate_5_Downside_Risk_Logistic | 0 | 0.00% | 0.11 | 0.11 | 5d | `2467d16298...` |
| `PRED-2026-10-16-ITC-Candidate1_Ridge_5d` | ITC | Candidate_1_Ridge_5d | 1 | +0.40% | 0.00 | 0.20 | 5d | `fcae9581f1...` |
| `PRED-2026-10-16-ITC-Candidate2_Logistic_5d` | ITC | Candidate_2_Logistic_5d | 1 | +0.13% | 0.00 | 0.53 | 5d | `df33f3893f...` |
| `PRED-2026-10-16-ITC-Candidate3_HistGBM_5d` | ITC | Candidate_3_HistGBM_5d | 0 | -0.06% | 0.00 | 0.48 | 5d | `21b96a9ce0...` |
| `PRED-2026-10-16-ITC-Candidate4_Family_E_Rel_Strength` | ITC | Candidate_4_Family_E_Rel_Strength | -1 | -0.66% | 0.00 | 1.00 | 5d | `b18d203875...` |
| `PRED-2026-10-16-ITC-Candidate5_Downside_Risk_Logistic` | ITC | Candidate_5_Downside_Risk_Logistic | 0 | 0.00% | 0.08 | 0.08 | 5d | `9aeb24e101...` |
| `PRED-2026-10-16-RELIANCE-Candidate1_Ridge_5d` | RELIANCE | Candidate_1_Ridge_5d | -1 | -0.73% | 0.00 | 0.37 | 5d | `aa87f2ff83...` |
| `PRED-2026-10-16-RELIANCE-Candidate2_Logistic_5d` | RELIANCE | Candidate_2_Logistic_5d | 0 | -0.19% | 0.00 | 0.45 | 5d | `fe33ec366d...` |
| `PRED-2026-10-16-RELIANCE-Candidate3_HistGBM_5d` | RELIANCE | Candidate_3_HistGBM_5d | 1 | +0.55% | 0.00 | 0.64 | 5d | `c512ca8777...` |
| `PRED-2026-10-16-RELIANCE-Candidate4_Family_E_Rel_Strength` | RELIANCE | Candidate_4_Family_E_Rel_Strength | 1 | +0.66% | 0.00 | 1.00 | 5d | `fb87be0fa6...` |
| `PRED-2026-10-16-RELIANCE-Candidate5_Downside_Risk_Logistic` | RELIANCE | Candidate_5_Downside_Risk_Logistic | 0 | 0.00% | 0.23 | 0.23 | 5d | `3c8d377b31...` |
| `PRED-2026-10-16-TCS-Candidate1_Ridge_5d` | TCS | Candidate_1_Ridge_5d | 1 | +0.38% | 0.00 | 0.19 | 5d | `d061c0d5a3...` |
| `PRED-2026-10-16-TCS-Candidate2_Logistic_5d` | TCS | Candidate_2_Logistic_5d | 1 | +0.13% | 0.00 | 0.53 | 5d | `170e7e39c4...` |
| `PRED-2026-10-16-TCS-Candidate3_HistGBM_5d` | TCS | Candidate_3_HistGBM_5d | 0 | -0.42% | 0.00 | 0.39 | 5d | `068ba0156d...` |
| `PRED-2026-10-16-TCS-Candidate4_Family_E_Rel_Strength` | TCS | Candidate_4_Family_E_Rel_Strength | -1 | -1.62% | 0.00 | 1.00 | 5d | `f40954b038...` |
| `PRED-2026-10-16-TCS-Candidate5_Downside_Risk_Logistic` | TCS | Candidate_5_Downside_Risk_Logistic | 0 | 0.00% | 0.07 | 0.07 | 5d | `4e2e2bf65d...` |

---

## 5. Five-Day Settlement Tracking & Calendar Protection

To eliminate lookahead bias and prevent premature settlement, `LedgerMonitor` enforces strict NSE trading calendar counting:
- Entry Session Date: **Friday, 2026-10-16**
- Session 1: Monday, 2026-10-19
- Exchange Holiday (Diwali): Tuesday, 2026-10-20 (Skipped)
- Session 2: Wednesday, 2026-10-21
- Session 3: Thursday, 2026-10-22
- Session 4: Friday, 2026-10-23
- Weekend: Saturday 10-24 & Sunday 10-25 (Skipped)
- **Session 5 (Maturity Session): Monday, 2026-10-26**

As of `2026-10-16`:
- **Completed Trading Sessions:** 0
- **Premature Settlements:** 0
- **Pending Outcomes:** 20
- **Outcome Ledger Rows:** 0

All 20 predictions are preserved in `PENDING` state and will strictly be evaluated when session `2026-10-26` closes.

---

## 6. Restart & Recovery Audit Summary

An immediate restart test was performed to verify idempotency:
- Command: `.venv/bin/python scripts/run_phase5_2_4_daily_observation.py --date 2026-10-16`
- Predictions Generated: 20
- Predictions Skipped (Idempotent Duplicate Rejection): 20
- Net New Ledger Writes: 0
- Pre-Restart Line Count: 20
- Post-Restart Line Count: 20
- Duplicate Record Count: 0

Full details are documented in [docs/PHASE5_2_5_RESTART_RECOVERY_REPORT.md](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_5_RESTART_RECOVERY_REPORT.md).

---

## 7. Deliverables & Audit Files Summary

| Deliverable Artifact | Description | Status |
| :--- | :--- | :--- |
| [docs/PHASE5_2_5_FIRST_SESSION_VALIDATION.md](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_5_FIRST_SESSION_VALIDATION.md) | Comprehensive operational validation report | **CERTIFIED** |
| [docs/PHASE5_2_5_PREDICTION_LEDGER_AUDIT.json](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_5_PREDICTION_LEDGER_AUDIT.json) | Audit of all 20 prospective prediction records | **CERTIFIED** |
| [docs/PHASE5_2_5_MODEL_CHECKSUM_VERIFICATION.json](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_5_MODEL_CHECKSUM_VERIFICATION.json) | Cryptographic SHA-256 model verification | **CERTIFIED** |
| [docs/PHASE5_2_5_DATA_QUALITY_REPORT.json](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_5_DATA_QUALITY_REPORT.json) | Market data geometric & completeness audit | **CERTIFIED** |
| [docs/PHASE5_2_5_RESTART_RECOVERY_REPORT.md](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_5_RESTART_RECOVERY_REPORT.md) | Idempotent restart & fault recovery report | **CERTIFIED** |
| [docs/PHASE5_2_5_FINAL_DECISION.md](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_5_FINAL_DECISION.md) | Authoritative verdict & operational signoff | **CERTIFIED** |
