# STOCK_BOT — BLOCK 5 DATA INTEGRITY & HOLDING PERIOD AUDIT REPORT

**Auditor:** Financial Systems Reliability Engineer & Independent Quantitative Auditor  
**Evaluation Scope:** Prospective Evaluation Block 5 (`BLOCK_05`)  
**Instruments Under Audit:** 11 instruments (NIFTY 50 Index + 10 Liquid Equities)  
**Signal Cutoff Reference:** Wednesday, November 18, 2026 at 15:30:00 IST  
**Holding Horizon:** 5 Regular Exchange Sessions (2026-11-19, 2026-11-20, 2026-11-23, 2026-11-25, 2026-11-26)  
**System Clock at Audit:** `2026-11-20T09:19:38+05:30`  
**Audit Standard:** Zero synthetic candles, zero lookahead, immutable raw file SHA-256 validation  
**Data Integrity Verdict:** **PRE-SIGNAL DATA CERTIFIED — HOLDING DATA PENDING (FAIL-CLOSED NON-SETTLED)**

---

## 1. Pre-Signal Data Integrity & Lineage (Cutoff: Nov 18 15:30 IST)

All candidate predictions for Block 5 were generated strictly at the November 18, 2026 close (15:30:00 IST) using raw Upstox 5-minute candle chunks (`chunk_00` through `chunk_18`).

### Physical Raw Data Hash Register (Pre-Signal Lineage)

| Instrument | Chunk File | Total 5-Min Bars | File Size (Bytes) | SHA-256 Checksum | Lineage Audit |
| :--- | :--- | :---: | :---: | :--- | :---: |
| **NIFTY 50** | `NIFTY_50_chunk_18_2026-11-12_2026-11-18.json` | 375 | 53,892 | `8c60ce394c86cb32cfcb7ee17b2b73bc36746614138e4a9e5a87a224a18ceb26` | **VERIFIED** |
| **AXISBANK** | `AXISBANK_chunk_18_2026-11-12_2026-11-18.json` | 375 | 53,735 | `f6a40c66046e382b6381e4b33346f04cbb8f96425ad87fc15316dbb696cfc3c8` | **VERIFIED** |
| **BHARTIARTL** | `BHARTIARTL_chunk_18_2026-11-12_2026-11-18.json` | 375 | 53,749 | `f1bb43b35372332aa6522c7a7e8ca37a0989f63ceee8bc653b6fa0f15c7e1694` | **VERIFIED** |
| **HDFCBANK** | `HDFCBANK_chunk_18_2026-11-12_2026-11-18.json` | 375 | 53,728 | `1ea00d81b490ceaa54228c2ff2d89a744275ff0d1f30740a6b7d5bfd9ae75765` | **VERIFIED** |
| **ICICIBANK** | `ICICIBANK_chunk_18_2026-11-12_2026-11-18.json` | 375 | 53,822 | `bdf5033758364c1aa327ec263152668fc599b821df2a16d5103c812d4a3ef561` | **VERIFIED** |
| **INFY** | `INFY_chunk_18_2026-11-12_2026-11-18.json` | 375 | 53,724 | `1f33f443b7be04261eeae1df1936b80155b991da4043b23e1ca039a5c889f899` | **VERIFIED** |
| **ITC** | `ITC_chunk_18_2026-11-12_2026-11-18.json` | 375 | 53,689 | `b6e140d3a5a73e16428c94625b18ce43ec561d3683f2a7db78a87677a2886f45` | **VERIFIED** |
| **LT** | `LT_chunk_18_2026-11-12_2026-11-18.json` | 375 | 53,691 | `2dbe2c75a96096bf85d99b2e8ee1c3a6e3d2aaef3089d38c6428807fa56ca34e` | **VERIFIED** |
| **RELIANCE** | `RELIANCE_chunk_18_2026-11-12_2026-11-18.json` | 375 | 53,893 | `5f2b84234c9cfa0ee8fa2aeb384c264a7810ff4c1a84f3e601ca2f9df0ba54e5` | **VERIFIED** |
| **SBIN** | `SBIN_chunk_18_2026-11-12_2026-11-18.json` | 375 | 54,585 | `278918fc5cf038c116c9360814bb60361362e49ae22ca8474dc2578ea330c6fa` | **VERIFIED** |
| **TCS** | `TCS_chunk_18_2026-11-12_2026-11-18.json` | 375 | 53,611 | `15e1f0e4b1a454d6d376ca7697478df8849b38031d683713f02ee195bc796dd9` | **VERIFIED** |

### Geometric & Chronological Validation
- **Chronological Ordering:** Strict descending order by timestamp verified across all 11 chunk files.
- **Timestamp Duplication:** 0 duplicate timestamps detected.
- **OHLC Consistency:** 0 geometric anomalies ($High \ge \max(Open, Close)$, $Low \le \min(Open, Close)$).
- **Synthetic Data:** 0 synthetic, interpolated, or smoothed candles detected.

---

## 2. Block 5 Five-Session Holding Period Audit

The scheduled holding period for Block 5 consists of five consecutive regular exchange sessions under the official NSE equity holiday calendar:

| Session # | Session Date | Day of Week | Exchange Holiday / Calendar Status | Holding Period Status (at Clock Nov 20 09:19 IST) |
| :-: | :-: | :-: | :--- | :--- |
| **Session 1** | **2026-11-19** | Thursday | Regular Exchange Trading Day (09:15–15:30 IST) | **COMPLETED** |
| **Session 2** | **2026-11-20** | Friday | Regular Exchange Trading Day (09:15–15:30 IST) | **CURRENTLY OPENING (Active Observation)** |
| **Weekend** | 2026-11-21 | Saturday | Exchange Weekend (Closed) | Market Closed |
| **Weekend** | 2026-11-22 | Sunday | Exchange Weekend (Closed) | Market Closed |
| **Session 3** | **2026-11-23** | Monday | Regular Exchange Trading Day (09:15–15:30 IST) | **FUTURE SESSION (Unelapsed)** |
| **Holiday** | 2026-11-24 | Tuesday | Gurunanak Jayanti (Exchange Closed) | Exchange Holiday |
| **Session 4** | **2026-11-25** | Wednesday | Regular Exchange Trading Day (09:15–15:30 IST) | **FUTURE SESSION (Unelapsed)** |
| **Session 5** | **2026-11-26** | Thursday | Prescribed Exit Session (15:30 IST Close) | **FUTURE SESSION (Unelapsed)** |

---

## 3. Holding Data Availability Audit & Gate Verdict

### A. Mandatory Data Requirements
1. **Holding Period Completeness:** Exactly 375 valid 5-minute bars per instrument across the 5 sessions ($75 \times 5 = 375$ bars per instrument; 4,125 bars total).
2. **Authenticity:** All bars must originate from authentic exchange trade records. Zero synthetic, interpolated, or simulated candles allowed.
3. **Maturity Condition:** Outcome processing and settlement are strictly prohibited until Session 5 closing auction (Thursday, November 26, 2026 at 15:30:00 IST) has elapsed.

### B. Current Audit Reality
- System wall-clock timestamp is `2026-11-20T09:19:38+05:30`.
- Only Session 1 (Nov 19) has elapsed; Session 2 is currently opening (`SESSION-20261120-STAGE-B`).
- Sessions 3, 4, 5 (Nov 23, 25, 26) have not occurred.
- The authentic post-settlement chunk (`chunk_19`) cannot exist until the closing auction of Session 5.

### C. Gate Verdict
```
DATA_GATE_STATUS: PENDING_FUTURE_HOLDING_SESSIONS
SETTLEMENT_LOCK: FAIL-CLOSED ENFORCED
LIFECYCLE_STATE: INITIALIZED_AWAITING_HOLDING_PERIOD
```

Under Task 5 non-negotiable rules:
> *"If any data requirement fails, keep the block in a non-settled state. Never manufacture missing candles."*

Block 5 is kept in an **UNSETTLED** state (`INITIALIZED_AWAITING_HOLDING_PERIOD`). Predictions remain cryptographically frozen in `BLOCK_05_PREDICTION_LEDGER.csv` with SHA-256 hash `384862c8b31c785c00bd01b1d5626d3d56bc9fac88b343606a1faff8b1a74230`.
