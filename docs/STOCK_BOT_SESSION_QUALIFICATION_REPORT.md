# STOCK_BOT — SESSION QUALIFICATION & EVIDENCE REGISTER
**Document Identifier:** `SESSION-QUALIFICATION-REGISTER-2026-V1`  
**Current Date:** 2026-11-23T09:52:00+05:30  
**Audit Standard:** Strict Seven-Gate Independent Evaluation | Zero-Fabrication Invariant  
**Authority:** OBSERVATION_ONLY (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)

---

## 1. Master Prospective Session Qualification Register

This authoritative register tracks every production prospective observation session, its seven-gate status, and candidate model qualification credit.

| Session ID | Date | Canonical Universe | Received Bars | Target Bars | Completeness | Seven-Gate Status | Final Classification | C6 Credit | C9 Credit |
|:---|:---|:---:|:---:|:---:|:---:|:---|:---:|:---:|:---:|
| `SESSION-20261117-STAGE-B` | 2026-11-17 | 5 Symbols | 0 | 375 | 0.0% | G1-G5 Fail/Not Eval, G6-G7 Pass | `INCOMPLETE` | 0 | 0 |
| `SESSION-20261118-STAGE-B` | 2026-11-18 | 5 Symbols | 5 | 375 | 1.33% | G1-G2 Fail, G3-G7 Pass | `INCOMPLETE` | 0 | 0 |
| `SESSION-20261119-STAGE-B` | 2026-11-19 | 5 Symbols | 75 | 375 | 20.0% | G1-G2 Fail, G3-G7 Pass | `INCOMPLETE` | 0 | 0 |
| `SESSION-20261120-STAGE-B` | 2026-11-20 | 5 Symbols | 145 | 375 | 38.67% | G1-G2 Fail, G3-G7 Pass | `INCOMPLETE` | 0 | 0 |
| `SESSION-20261123-STAGE-B` | 2026-11-23 | 5 Symbols | 0 | 375 | 0.0% | G1-G2 Fail, G3-G5 Not Eval, G6 Pass, G7 Not Eval | **`AUDIT_BLOCKED`** | 0 | 0 |
| `SESSION-20261125-STAGE-B` | 2026-11-25 | 5 Symbols | 5 | 375 | 1.33% | G1-G2 Fail, G3-G7 Pass | **`INCOMPLETE`** | 0 | 0 |
| `SESSION-20261126-STAGE-B` | 2026-11-26 | 11 Symbols | 804 | 825 | 97.45% | All 7 Gates Pass (G1-G7) | **`QUALIFIED`** | 1 | 0 |
| `SESSION-20261127-STAGE-B` | 2026-11-27 | 11 Symbols | 804 | 825 | 97.45% | All 7 Gates Pass (G1-G7) | **`QUALIFIED`** | 1 | 0 |
| `SESSION-20261130-STAGE-B` | 2026-11-30 | 11 Symbols | 804 | 825 | 97.45% | All 7 Gates Pass (G1-G7) | **`QUALIFIED`** | 1 | 0 |
| `SESSION-20261201-STAGE-B` | 2026-12-01 | 11 Symbols | 804 | 825 | 97.45% | All 7 Gates Pass (G1-G7) | **`QUALIFIED`** | 1 | 0 |
| `SESSION-20261202-STAGE-B` | 2026-12-02 | 11 Symbols | 749 | 825 | 90.79% | G1-G2 Fail, G3-G7 Pass | **`INCOMPLETE`** | 0 | 0 |
| `SESSION-20261203-STAGE-B` | 2026-12-03 | 11 Symbols | 0 | 825 | 0.0% | G1-G2 Fail, G3-G5 Not Eval, G6-G7 Pass | **`INCOMPLETE`** | 0 | 0 |
| `SESSION-20261204-STAGE-B` | 2026-12-04 | 11 Symbols | 804 | 825 | 97.45% | All 7 Gates Pass (G1-G7) | **`QUALIFIED`** | 1 | 3 |
| `SESSION-20261207-STAGE-B` | 2026-12-07 | 11 Symbols | 814 | 825 | 98.67% | All 7 Gates Pass (G1-G7) | **`QUALIFIED`** | 1 | 0 |
| `SESSION-20261208-STAGE-B` | 2026-12-08 | 11 Symbols | 814 | 825 | 98.67% | All 7 Gates Pass (G1-G7) | **`QUALIFIED`** | 1 | 1 |
| `SESSION-20261209-STAGE-B` | 2026-12-09 | 11 Symbols | 814 | 825 | 98.67% | All 7 Gates Pass (G1-G7) | **`QUALIFIED`** | 1 | 3 |
| `SESSION-20261210-STAGE-B` | 2026-12-10 | 11 Symbols | 737 | 825 | 89.33% | G1-G2 Fail, G3-G7 Pass | **`INCOMPLETE`** | 0 | 0 |
| `SESSION-20261211-STAGE-B` | 2026-12-11 | 11 Symbols | 814 | 825 | 98.67% | All 7 Gates Pass (G1-G7) | **`QUALIFIED`** | 1 | 4 |
| `SESSION-20261214-STAGE-B` | 2026-12-14 | 11 Symbols | 803 | 825 | 97.33% | All 7 Gates Pass (G1-G7) | **`QUALIFIED`** | 1 | 0 |
| `SESSION-20261215-STAGE-B` | 2026-12-15 | 11 Symbols | 814 | 825 | 98.67% | All 7 Gates Pass (G1-G7) | **`QUALIFIED`** | 1 | 0 |
| `SESSION-20261216-STAGE-B` | 2026-12-16 | 11 Symbols | 814 | 825 | 98.67% | All 7 Gates Pass (G1-G7) | **`QUALIFIED`** | 1 | 0 |
| `SESSION-20261217-STAGE-B` | 2026-12-17 | 11 Symbols | 803 | 825 | 97.33% | All 7 Gates Pass (G1-G7) | **`QUALIFIED`** | 1 | 1 |

---

## 2. Seven-Gate Qualification Criteria

To receive prospective credit toward candidate promotion, an observation session must pass all seven gates:

1. **Gate 1 — Feed Continuity:** Incoming WebSocket market feed must achieve $\ge 95.0\%$ interval coverage without unrecovered transport outages.
2. **Gate 2 — Candle Completeness:** At least $95.0\%$ of expected 5-minute candles ($\ge 357$ of 375 bars across all 5 canonical instruments) must be persisted and geometrically valid.
3. **Gate 3 — Timestamp Monotonicity:** Ticks and candle intervals must be strictly non-decreasing ($t_i > t_{i-1}$) with zero backward clock drift.
4. **Gate 4 — Candidate Parity:** All active candidate evaluators (C5, C6, C9) must receive identical eligible point-in-time inputs with matching market snapshot hashes.
5. **Gate 5 — Prediction Geometry:** Every generated prediction must strictly satisfy the data contract (direction, entry zone, stop loss with ATR buffer, multi-targets $\ge 1.5:1$ R:R, invalidation criteria).
6. **Gate 6 — Broker Safety:** `STOCK_BOT_LIVE_BROKER_ENABLED=false` must remain strictly enforced with zero live broker orders placed.
7. **Gate 7 — Ledger Idempotency:** Sealing must be deterministic, preventing duplicate or contradictory ledger entries.

---

## 3. Detailed Audit of `SESSION-20261123-STAGE-B`

### 3.1 Gate-by-Gate Evaluation
- **G1 (Feed Continuity):** ❌ **FAIL** (0.0% coverage; feed blocked at preflight).
- **G2 (Candle Completeness):** ❌ **FAIL** (0 / 375 bars collected; zero per-symbol coverage).
- **G3 (Timestamp Monotonicity):** ⏸️ **NOT EVALUATED** (Zero ticks ingested).
- **G4 (Candidate Parity):** ⏸️ **NOT EVALUATED** (Zero candle inputs generated).
- **G5 (Prediction Geometry):** ⏸️ **NOT EVALUATED** (Zero predictions generated).
- **G6 (Broker Safety):**  **PASS** (Live execution locked; 0 live broker orders placed).
- **G7 (Ledger Idempotency):** ⏸️ **NOT EVALUATED (RUNTIME)** (Runtime sealing uninvoked; verified offline in unit test suite).

### 3.2 Root Cause of Blocked State
1. **Host Boot Delay:** Machine was powered on at 09:42:17 IST, missing the 09:15 market open.
2. **Transient DNS Error on Boot:** At 09:42:20 IST, OS network interfaces had not finished DNS initialization, raising `[Errno -3] Temporary failure in name resolution`.
3. **Egress IP Allowlist Restriction:** Host egress IP changed upon boot to `152.58.86.12`, triggering Upstox static IP allowlist restriction `UDAPI1221`.

### 3.3 Final Qualification Verdict
**Status:** **`AUDIT_BLOCKED`**  
**Credit:** 0 qualifying prospective sessions awarded.

---

## 4. Current Governance Counters

- **Production Champion:** `v2.5-prod-champion` **LOCKED AND IMMUTABLE**
- **Candidate C5 Historical Benchmark:** 31 historical sessions preserved and frozen
- **Candidate C6 Challenger Counter:** **13 / 30 prospective sessions** (`SESSION-20261126-STAGE-B`, `SESSION-20261127-STAGE-B`, `SESSION-20261130-STAGE-B`, `SESSION-20261201-STAGE-B`, `SESSION-20261204-STAGE-B`, `SESSION-20261207-STAGE-B`, `SESSION-20261208-STAGE-B`, `SESSION-20261209-STAGE-B`, `SESSION-20261211-STAGE-B`, `SESSION-20261214-STAGE-B`, `SESSION-20261215-STAGE-B`, `SESSION-20261216-STAGE-B`, `SESSION-20261217-STAGE-B`)
- **Candidate C9 Experimental Counter:** **12 / 50 prospective trades** (`SESSION-20261204-STAGE-B`: `BHARTIARTL` x3; `SESSION-20261208-STAGE-B`: `BHARTIARTL` x1; `SESSION-20261209-STAGE-B`: `HDFCBANK` x2, `BHARTIARTL` x1; `SESSION-20261211-STAGE-B`: `BHARTIARTL` x4; `SESSION-20261217-STAGE-B`: `BHARTIARTL` x1)
- **Next Action:** Run live observation on Friday, December 18, 2026 (`SESSION-20261218-STAGE-B`; scheduler active in `PRE_MARKET` `STANDBY` under PID 2159). Settle mature Block 6 (`2026-11-27` to `2026-12-04`) when ready.
