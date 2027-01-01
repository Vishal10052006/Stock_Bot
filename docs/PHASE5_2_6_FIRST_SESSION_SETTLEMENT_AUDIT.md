# STOCK_BOT — PHASE 5.2.6: FIRST SESSION OUTCOME SETTLEMENT & PROVENANCE AUDIT

**Operational Stage:** Phase 5.2.6 First Session Settlement & Provenance Audit  
**Entry Session Date:** `2026-10-16` (Friday)  
**Historical Cutoff Boundary:** `2026-10-15`  
**Current Audit Timestamp:** `2026-11-15T11:42:19+05:30`  
**Governance Authority:** `OBSERVATION_ONLY`  
**Live Broker Execution:** `LOCKED / DISABLED` (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)  
**Real Capital Allocation:** `INR 0.00`  

---

## 1. Executive Summary

This independent audit investigates the maturation status, settlement feasibility, and underlying market data provenance of the first prospective observation session recorded on October 16, 2026 (`2026-10-16`).

### Key Audit Findings:
1. **Horizon Reconciliation & Status Disambiguation:**
   - The authoritative NSE trading calendar establishes that the 5-session forward holding horizon required completed sessions on: **Oct 19, Oct 21, Oct 22, Oct 23, and Oct 26** (accounting for the Oct 20 Diwali exchange holiday and weekends).
   - Expected maturity date: **October 26, 2026**.
   - As of the historical snapshot date (`2026-10-16`), the predictions were correctly held as **`PENDING`** (0 sessions elapsed).
   - As of the current operational date (`2026-11-15`), the calendar horizon has completely elapsed. However, because market feed data for Session 5 (`2026-10-26`) was never captured or ingested, the 20 predictions cannot be settled with authentic market prices. Their operational status is **`BLOCKED_MISSING_DATA`**.
2. **Strict Outcome Settlement Governance:**
   - In accordance with non-negotiable rules forbidding synthetic price generation or partial-horizon settlement, all 20 predictions are preserved as **`UNSETTLED`**. Zero fabricated outcomes have entered the outcome ledger.
   - Genuine high-frequency Upstox data was audited across Sessions 1 to 4 (`2026-10-19` through `2026-10-23`), enabling diagnostic tracking of intermediate path trajectories.
3. **Volume Provenance Determination:**
   - The uniform volume figure of `2,535,000` reported in Phase 5.2.5 was an **aggregated tick-count proxy multiplier** ($2,535 \text{ ticks} \times 1,000$), not actual traded volume. Genuine exchange volumes were 5x to 11x higher ($12.1\text{M}$ to $28.9\text{M}$ shares).
   - Models using volume features (Candidates 1, 2, 3, and 5) experienced compressed volume terms, while Candidate 4 (relative strength) was unaffected.
4. **Market Coverage Root Cause:**
   - The six missing universe securities (`AXISBANK`, `BHARTIARTL`, `ICICIBANK`, `INFY`, `LT`, `SBIN`) were absent because the shadow runner feed was pinned to a legacy 5-symbol subscription list. All six securities were actively traded on the NSE.
5. **Ledger Integrity Invariants:**
   - 100% of the original 20 prediction IDs, cryptographic hashes, and schema fields remain completely unmodified. Dual-format parity (JSONL and Parquet) is fully preserved.

---

## 2. Date and Horizon Reconciliation

### 2.1 Authoritative Calendar Lineage
Using `market/data/historical/nse_calendar.py`, the five completed trading sessions following Friday, October 16, 2026 are:

| Sequence | Date | Exchange Day Classification | Data Status on Disk | Notes |
| :--- | :--- | :--- | :--- | :--- |
| **Entry** | `2026-10-16` | Regular Trading Session (Friday) | **OBSERVED / VALID** | 12,675 ticks & 75 5m candles |
| **Session 1** | `2026-10-19` | Regular Trading Session (Monday) | **OBSERVED / VALID** | Full 75 5m candles in `H16_DATA` |
| **Holiday** | `2026-10-20` | Diwali Laxmi Pujan / Balipratipada | **EXCHANGE HOLIDAY** | Non-trading day (skipped) |
| **Session 2** | `2026-10-21` | Regular Trading Session (Wednesday) | **OBSERVED / VALID** | Full 75 5m candles in `H16_DATA` |
| **Session 3** | `2026-10-22` | Regular Trading Session (Thursday) | **OBSERVED / VALID** | Full 75 5m candles in `H16_DATA` |
| **Session 4** | `2026-10-23` | Regular Trading Session (Friday) | **OBSERVED / VALID** | Full 75 5m candles in `H16_DATA` |
| **Weekend** | `2026-10-24` | Non-Trading Day (Saturday) | **WEEKEND** | Skipped |
| **Weekend** | `2026-10-25` | Non-Trading Day (Sunday) | **WEEKEND** | Skipped |
| **Session 5** | `2026-10-26` | **Maturity Session** (Monday) | **MISSING FROM FEED** | No market candles or cycles |

### 2.2 Status Disambiguation
- **Point-in-Time Snapshot Status (as of 2026-10-16):** `PENDING` (0 completed sessions elapsed).
- **Current Operational Status (as of 2026-11-15):** **`BLOCKED_MISSING_DATA`**.
  Although 21 calendar days have passed, the observation engine lacks the fifth trading session's closing prices. Per governance, predictions must **not** be left pending without documentation, nor settled using incomplete data.

---

## 3. Intermediate Realized Market Trajectory (Sessions 1 to 4)

Using authentic Upstox exchange candles captured in `paper/sessions/H16_DATA/raw_chunks/`, the cumulative returns and Maximum Adverse Excursions (MAE) were tracked from entry close through Session 4 (`2026-10-23`):

| Symbol | Entry Close (2026-10-16) | Day 1 Close (10-19) | Day 2 Close (10-21) | Day 3 Close (10-22) | Day 4 Close (10-23) | Day 4 Gross Return | Day 4 Net Return (35 bps) | Day 4 Low (MAE) |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **HDFCBANK** | 728.85 | 712.00 | 706.95 | 694.05 | 692.80 | -4.95% | -5.30% | 686.85 (-5.76%) |
| **ITC** | 263.50 | 260.80 | 262.00 | 258.90 | 257.90 | -2.13% | -2.48% | 254.80 (-3.30%) |
| **RELIANCE** | 1211.20 | 1202.00 | 1209.00 | 1184.50 | 1190.00 | -1.75% | -2.10% | 1163.10 (-3.97%) |
| **TCS** | 2465.00 | 2460.90 | 2529.00 | 2506.90 | 2530.00 | +2.64% | +2.29% | 2432.10 (-1.33%) |

---

## 4. Outcome Settlement Status by Prediction ID

All 20 original predictions are documented below. Every record is classified as `UNSETTLED_BLOCKED_MISSING_DATA` due to the absence of Day 5 (`2026-10-26`) closing data:

| Prediction ID | Symbol | Model Name | Pred Dir | Pred Ret | Day 4 Gross Ret | Day 4 Net Ret | Day 4 Match? | 5d Settlement Status |
| :--- | :--- | :--- | :---: | :---: | :---: | :---: | :---: | :--- |
| `PRED-2026-10-16-HDFCBANK-Candidate1_Ridge_5d` | HDFCBANK | Candidate_1_Ridge_5d | -1 | -0.39% | -4.95% | -5.30% | **YES** | `BLOCKED_MISSING_DATA` |
| `PRED-2026-10-16-HDFCBANK-Candidate2_Logistic_5d` | HDFCBANK | Candidate_2_Logistic_5d | 0 | -0.13% | -4.95% | -5.30% | **YES** | `BLOCKED_MISSING_DATA` |
| `PRED-2026-10-16-HDFCBANK-Candidate3_HistGBM_5d` | HDFCBANK | Candidate_3_HistGBM_5d | 1 | +0.42% | -4.95% | -5.30% | **NO** | `BLOCKED_MISSING_DATA` |
| `PRED-2026-10-16-HDFCBANK-Candidate4_Family_E_Rel_Strength` | HDFCBANK | Candidate_4_Family_E_Rel_Strength | 1 | +1.62% | -4.95% | -5.30% | **NO** | `BLOCKED_MISSING_DATA` |
| `PRED-2026-10-16-HDFCBANK-Candidate5_Downside_Risk_Logistic` | HDFCBANK | Candidate_5_Downside_Risk_Logistic | 0 | 0.00% | -4.95% | -5.30% | Downside Triggered | `BLOCKED_MISSING_DATA` |
| `PRED-2026-10-16-ITC-Candidate1_Ridge_5d` | ITC | Candidate_1_Ridge_5d | 1 | +0.40% | -2.13% | -2.48% | **NO** | `BLOCKED_MISSING_DATA` |
| `PRED-2026-10-16-ITC-Candidate2_Logistic_5d` | ITC | Candidate_2_Logistic_5d | 1 | +0.13% | -2.13% | -2.48% | **NO** | `BLOCKED_MISSING_DATA` |
| `PRED-2026-10-16-ITC-Candidate3_HistGBM_5d` | ITC | Candidate_3_HistGBM_5d | 0 | -0.06% | -2.13% | -2.48% | **YES** | `BLOCKED_MISSING_DATA` |
| `PRED-2026-10-16-ITC-Candidate4_Family_E_Rel_Strength` | ITC | Candidate_4_Family_E_Rel_Strength | -1 | -0.66% | -2.13% | -2.48% | **YES** | `BLOCKED_MISSING_DATA` |
| `PRED-2026-10-16-ITC-Candidate5_Downside_Risk_Logistic` | ITC | Candidate_5_Downside_Risk_Logistic | 0 | 0.00% | -2.13% | -2.48% | Downside Triggered | `BLOCKED_MISSING_DATA` |
| `PRED-2026-10-16-RELIANCE-Candidate1_Ridge_5d` | RELIANCE | Candidate_1_Ridge_5d | -1 | -0.73% | -1.75% | -2.10% | **YES** | `BLOCKED_MISSING_DATA` |
| `PRED-2026-10-16-RELIANCE-Candidate2_Logistic_5d` | RELIANCE | Candidate_2_Logistic_5d | 0 | -0.19% | -1.75% | -2.10% | **YES** | `BLOCKED_MISSING_DATA` |
| `PRED-2026-10-16-RELIANCE-Candidate3_HistGBM_5d` | RELIANCE | Candidate_3_HistGBM_5d | 1 | +0.55% | -1.75% | -2.10% | **NO** | `BLOCKED_MISSING_DATA` |
| `PRED-2026-10-16-RELIANCE-Candidate4_Family_E_Rel_Strength` | RELIANCE | Candidate_4_Family_E_Rel_Strength | 1 | +0.66% | -1.75% | -2.10% | **NO** | `BLOCKED_MISSING_DATA` |
| `PRED-2026-10-16-RELIANCE-Candidate5_Downside_Risk_Logistic` | RELIANCE | Candidate_5_Downside_Risk_Logistic | 0 | 0.00% | -1.75% | -2.10% | Downside Triggered | `BLOCKED_MISSING_DATA` |
| `PRED-2026-10-16-TCS-Candidate1_Ridge_5d` | TCS | Candidate_1_Ridge_5d | 1 | +0.38% | +2.64% | +2.29% | **YES** | `BLOCKED_MISSING_DATA` |
| `PRED-2026-10-16-TCS-Candidate2_Logistic_5d` | TCS | Candidate_2_Logistic_5d | 1 | +0.13% | +2.64% | +2.29% | **YES** | `BLOCKED_MISSING_DATA` |
| `PRED-2026-10-16-TCS-Candidate3_HistGBM_5d` | TCS | Candidate_3_HistGBM_5d | 0 | -0.42% | +2.64% | +2.29% | **NO** | `BLOCKED_MISSING_DATA` |
| `PRED-2026-10-16-TCS-Candidate4_Family_E_Rel_Strength` | TCS | Candidate_4_Family_E_Rel_Strength | -1 | -1.62% | +2.64% | +2.29% | **NO** | `BLOCKED_MISSING_DATA` |
| `PRED-2026-10-16-TCS-Candidate5_Downside_Risk_Logistic` | TCS | Candidate_5_Downside_Risk_Logistic | 0 | 0.00% | +2.64% | +2.29% | No Downside Trigger | `BLOCKED_MISSING_DATA` |

---

## 5. Candidate Diagnostic Summary (Intermediate Day 4 Path)

| Candidate Model | Original Predictions | Valid 5d Settled | Missing / Blocked | Day 4 Directional Accuracy | Avg Predicted Return | Avg Day 4 Gross Return | Avg Day 4 Net Return |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Candidate 1 (Ridge 5d)** | 4 | 0 | 4 | 75.0% (3/4) | -0.08% | -1.55% | -1.90% |
| **Candidate 2 (Logistic 5d)** | 4 | 0 | 4 | 75.0% (3/4) | -0.02% | -1.55% | -1.90% |
| **Candidate 3 (HistGBM 5d)** | 4 | 0 | 4 | 25.0% (1/4) | +0.12% | -1.55% | -1.90% |
| **Candidate 4 (Family E RS)** | 4 | 0 | 4 | 25.0% (1/4) | 0.00% | -1.55% | -1.90% |
| **Candidate 5 (Downside Risk)** | 4 | 0 | 4 | Downside Triggers: 75% | 0.00% | -1.55% | -1.90% |

> [!IMPORTANT]
> **Methodological Disclaimer:** Intermediate Day 4 metrics are purely diagnostic tracking. They do not constitute completed trade outcomes or evidence of statistical edge. Zero profitability conclusions can be drawn from a single truncated session.
