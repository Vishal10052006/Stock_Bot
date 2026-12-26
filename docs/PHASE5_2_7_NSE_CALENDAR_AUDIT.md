# STOCK_BOT — PHASE 5.2.7: AUTHORITATIVE NSE CALENDAR & HORIZON AUDIT

**Operational Phase:** Phase 5.2.7 Prospective Data Integrity Recovery & Feed Coverage Correction  
**Evaluation Role:** Quantitative Systems Engineer, Exchange Operations Auditor  
**Governance Authority:** `OBSERVATION_ONLY`  
**Live Broker Dispatch:** `LOCKED / DISABLED`  
**Audit Timestamp:** `2026-11-15T11:59:00+05:30`  

---

## 1. Executive Summary

Precise forward outcome settlement depends on strict alignment with the National Stock Exchange of India (NSE) trading calendar. Phase 5.2.6 verified that while exchange holiday dates were present in `NSE_2026_TRADING_HOLIDAYS`, official holiday names were unmapped and Sunday Muhurat trading lacked explicit isolation logic.

Phase 5.2.7 enhances `market/data/historical/nse_calendar.py` with authoritative holiday naming, formal Muhurat session isolation, and calendar-aware holding horizon calculation.

---

## 2. Updated Authoritative NSE 2026 Holiday & Special Session Metadata

### 2.1 Regular Exchange Holidays (`NSE_2026_HOLIDAY_NAMES`)
The authoritative mapping proxy contains all 16 recognized holidays for 2026, including:
- **`2026-10-20`:** **Dussehra** (Tuesday) — Exchange Closed.
- **`2026-11-10`:** **Diwali-Balipratipada** (Tuesday) — Exchange Closed.
- **`2026-11-24`:** **Gurunanak Jayanti** (Tuesday) — Exchange Closed.
- **`2026-12-25`:** **Christmas** (Friday) — Exchange Closed.

### 2.2 Extraordinary Special Session (`NSE_2026_SPECIAL_SESSIONS`)
- **`2026-11-08`:** **Diwali Laxmi Pujan (Muhurat Trading)** (Sunday).
  - Exchange conducts a traditional 1-hour commemorative trading window (typically 18:15–19:15 IST).
  - **Holding Horizon Policy:** Sunday Muhurat sessions are **strictly excluded** from multi-day swing holding horizon calculations (`include_muhurat=False` by default). A 1-hour illiquid evening session cannot be equated to a standard 6-hour 15-minute regular session.

---

## 3. Enhanced Calendar Methods in `NSETradingCalendar`

| Method | Signature | Purpose & Behavior |
| :--- | :--- | :--- |
| `get_holiday_name(d)` | `(date) -> str \| None` | Returns official NSE holiday name (e.g. "Dussehra", "Diwali-Balipratipada") or `None`. |
| `is_special_muhurat_session(d)` | `(date) -> bool` | Returns `True` if date is Diwali Laxmi Pujan Muhurat session (`2026-11-08`). |
| `is_regular_full_session(d)` | `(date) -> bool` | Returns `True` strictly for standard weekday 09:15–15:30 sessions; excludes holidays and Muhurat sessions. |
| `count_completed_trading_sessions(start, end, include_muhurat=False)` | `(date, date, bool) -> int` | Counts regular completed trading sessions strictly between `(start, end]`. Skips Muhurat sessions by default. |
| `get_horizon_session(start, horizon_days=5, include_muhurat=False)` | `(date, int, bool) -> date` | Computes the exact future calendar date on which `horizon_days` full trading sessions have completed. |

---

## 4. Authoritative Holding Horizon Reconciliation (Session 2026-10-16)

Using `cal.get_horizon_session(date(2026, 10, 16), horizon_days=5)`:

| Elapsed Step | Calendar Date | Day of Week | Session Classification | Holding Counter |
| :---: | :---: | :---: | :--- | :---: |
| **Session 0** | `2026-10-16` | Friday | Regular Full Session (Prediction Timestamp) | — |
| — | `2026-10-17` | Saturday | Weekend | Skipped |
| — | `2026-10-18` | Sunday | Weekend | Skipped |
| **Session 1** | `2026-10-19` | Monday | Regular Full Session | **Day 1** |
| — | `2026-10-20` | Tuesday | **Dussehra Holiday** | Skipped |
| **Session 2** | `2026-10-21` | Wednesday | Regular Full Session | **Day 2** |
| **Session 3** | `2026-10-22` | Thursday | Regular Full Session | **Day 3** |
| **Session 4** | `2026-10-23` | Friday | Regular Full Session | **Day 4** |
| — | `2026-10-24` | Saturday | Weekend | Skipped |
| — | `2026-10-25` | Sunday | Weekend | Skipped |
| **Session 5** | `2026-10-26` | Monday | Regular Full Session (Maturity Session) | **Day 5** |

**Conclusion:** The exact maturity date for predictions recorded on `2026-10-16` is **Monday, October 26, 2026**. Outcome settlement strictly requires authentic market close observations from `2026-10-26`.
