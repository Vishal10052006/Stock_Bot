# STOCK_BOT — PHASE 5.2.48: ACTUAL DATA COVERAGE AUDIT

**Audit Date:** 2026-11-22  
**Target:** Persisted Session Data, Ingestion Logs & 11-Instrument Coverage  
**Auditor:** Quantitative Validation & Market Data Reliability Team  

---

## 1. EMPIRICAL SESSION PERSISTENCE AUDIT

An exhaustive inspection of real persisted market session artifacts in `.stock_bot_runtime/production_observation/` and `paper/sessions/scheduler_state.json` was conducted:

### Real Persisted Session Candle Records
1. **`SESSION-20261119-STAGE-B` (2026-11-19):**
   - Actual Persisted Completed Candles: **75 candles**
   - Distribution by Symbol:
     - `HDFCBANK`: 15 candles (09:15 to 10:30 IST)
     - `RELIANCE`: 15 candles (09:15 to 10:30 IST)
     - `TCS`: 15 candles (09:15 to 10:30 IST)
     - `ITC`: 15 candles (09:15 to 10:30 IST)
     - `BHARTIARTL`: 15 candles (09:15 to 10:30 IST)
   - Other 6 Instruments (`AXISBANK`, `ICICIBANK`, `INFY`, `LT`, `SBIN`, `NIFTY 50`): **0 candles (Unobserved)**.
   - Status: Session was interrupted at 10:30 IST due to workstation network/DNS resolution disconnect.

2. **`SESSION-20261120-STAGE-B` (2026-11-20):**
   - Actual Persisted Completed Candles: **145 candles**
   - Distribution by Symbol:
     - `HDFCBANK`: 29 candles (09:15 to 11:40 IST)
     - `RELIANCE`: 29 candles (09:15 to 11:40 IST)
     - `TCS`: 29 candles (09:15 to 11:40 IST)
     - `ITC`: 29 candles (09:15 to 11:40 IST)
     - `BHARTIARTL`: 29 candles (09:15 to 11:40 IST)
   - Other 6 Instruments (`AXISBANK`, `ICICIBANK`, `INFY`, `LT`, `SBIN`, `NIFTY 50`): **0 candles (Unobserved)**.
   - Status: Session interrupted at 11:40 IST; 145/375 bars (38.7% < 95.0% target). Qualification status: `INCOMPLETE`.

---

## 2. INSTRUMENT COVERAGE REALITY VS CODE READINESS

| Instrument | Segment | Key Resolution | Code Subscription | Persisted Session Data (Nov 19–20) | Operational Coverage Status |
|---|---|---|---|---|---|
| **HDFCBANK** | Cash EQ | `NSE_EQ\|INE040A01034` | YES | 44 completed bars | PILOT OBSERVED (PARTIAL) |
| **BHARTIARTL** | Cash EQ | `NSE_EQ\|INE397D01024` | YES | 44 completed bars | PILOT OBSERVED (PARTIAL) |
| **ITC** | Cash EQ | `NSE_EQ\|INE154A01025` | YES | 44 completed bars | PILOT OBSERVED (PARTIAL) |
| **RELIANCE** | Cash EQ | `NSE_EQ\|INE002A01018` | YES | 44 completed bars | PILOT OBSERVED (PARTIAL) |
| **TCS** | Cash EQ | `NSE_EQ\|INE467B01029` | YES | 44 completed bars | PILOT OBSERVED (PARTIAL) |
| **AXISBANK** | Cash EQ | `NSE_EQ\|INE238A01034` | YES (Phase 5.2.47) | 0 bars in historical files | PENDING ACTIVE LIVE SESSION |
| **ICICIBANK** | Cash EQ | `NSE_EQ\|INE090A01021` | YES (Phase 5.2.47) | 0 bars in historical files | PENDING ACTIVE LIVE SESSION |
| **INFY** | Cash EQ | `NSE_EQ\|INE009A01021` | YES (Phase 5.2.47) | 0 bars in historical files | PENDING ACTIVE LIVE SESSION |
| **LT** | Cash EQ | `NSE_EQ\|INE018A01030` | YES (Phase 5.2.47) | 0 bars in historical files | PENDING ACTIVE LIVE SESSION |
| **SBIN** | Cash EQ | `NSE_EQ\|INE062A01020` | YES (Phase 5.2.47) | 0 bars in historical files | PENDING ACTIVE LIVE SESSION |
| **NIFTY 50** | Index | `NSE_INDEX\|Nifty 50` | YES (Phase 5.2.47) | 0 bars in historical files | PENDING ACTIVE LIVE SESSION |

---

## 3. AUDIT DETERMINATION & FAIL-CLOSED COVERAGE BLOCKER

> **CRITICAL AUDIT VERDICT:**  
> The codebase is fully instrumented to subscribe, map, and aggregate all 11 instruments (verified in `tests/trading/test_full_11_instruments_coverage.py`). However, **real-world live operational coverage of all 11 instruments cannot be certified until the scheduler runs during live market hours outside the network sandbox**.

### Retained Operational Blockers
1. **Live Network Isolation:** The test environment runs inside a local sandbox without active Upstox WebSocket connectivity.
2. **Session Incompleteness:** Live sessions on Nov 19 and Nov 20 achieved only 15 and 29 bars per symbol (out of 75 required per session).
3. **Fail-Closed Enforcement:** Block 5 data coverage gate (`BlockSettlementGate`) correctly detects that 11 instruments with 375 bars each (4,125 total bars) are not yet present, firmly blocking settlement (`can_settle=false`).
