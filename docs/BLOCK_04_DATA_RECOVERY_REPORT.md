# STOCK_BOT — BLOCK 4 AUTHENTIC MARKET DATA RECOVERY REPORT

**Operational Phase:** Block 4 Prospective Evaluation Data Ingestion & Forensic Recovery  
**Authority:** Senior Quantitative Data Engineer & Financial Systems Reliability Engineer  
**Evaluation Block:** `BLOCK_04` (Prospective Evaluation Cohort 4)  
**Signal Cutoff:** Wednesday, 2026-11-11 15:30:00 IST  
**Holding Horizon:** Thursday, 2026-11-12 09:15:00 IST to Wednesday, 2026-11-18 15:30:00 IST (5 Regular Sessions)  
**Recovery Timestamp:** 2026-11-18T19:18:46+05:30  
**Manifest Deliverable:** [BLOCK_04_DATA_RECOVERY_MANIFEST.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/BLOCK_04_DATA_RECOVERY_MANIFEST.csv)  
**Hash Register:** [BLOCK_04_RAW_DATA_HASH_REGISTER.csv](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/BLOCK_04_RAW_DATA_HASH_REGISTER.csv)  

---

## 1. Executive Summary & Problem Resolution

During the scheduled Session 5 execution on November 18, 2026, the real-time paper observation daemon failed to complete 5-minute candle ingestion, logging:
`Network or DNS transport failure: [Errno -3] Temporary failure in name resolution` with only `25/375` bars captured. Consequently, Block 4 was placed into `MATURED_BUT_DATA_BLOCKED` and `UNSETTLED` in accordance with fail-closed financial systems governance.

This engineering operation diagnosed the root cause, implemented an authoritative data recovery pipeline via Upstox API v3, retrieved 100% of authentic 5-minute OHLCV candles, validated physical candle geometry and timestamp continuity, and persisted the authoritative raw data chunks as `chunk_18`.

### Core Recovery Metrics
- **Instruments Ingested:** 11 (10 certified equities + NIFTY 50 index benchmark).
- **Target Sessions:** 5 complete sessions (`2026-11-12`, `2026-11-13`, `2026-11-16`, `2026-11-17`, `2026-11-18`).
- **Candles per Instrument:** Exactly 375 5-minute candles ($5 \times 75 = 375$).
- **Total Universe Candles Recovered:** Exactly **4,125 candles** ($11 \times 375$).
- **Missing / Interpolated / Forward-Filled Candles:** **0 (0.00%)**.
- **Cryptographic Validation:** SHA-256 registered for every chunk.
- **Block 4 Lifecycle State:** Transitioned from `MATURED_BUT_DATA_BLOCKED` to **`MATURED_AWAITING_OUTCOME_PROCESSING`**.

---

## 2. Forensic Root Cause Analysis

### A. Transport Error: Sandbox Network Boundary vs. DNS Failure
- **Finding:** The execution environment operates by default in an isolated sandbox (`BypassSandbox: false`) where external network access and DNS socket resolution are blocked. When background ingestion scripts attempted to resolve `api.upstox.com`, the glibc resolver emitted `[Errno -3] Temporary failure in name resolution`.
- **Host Diagnostic:** On the unsandboxed host, DNS resolution to `api.upstox.com` resolves immediately in <12ms to Cloudflare anycast IPs (`104.18.40.77`, `172.64.149.246`). The public egress IP was verified as `144.16.2.235`.

### B. Upstox API v3 Endpoint Partitioning
- **Finding:** Upstox API v3 historical candle endpoints enforce distinct handling for closed historical sessions versus current intraday sessions:
  1. `/v3/historical-candle/{instrument_key}/minutes/5/{to_date}/{from_date}`: Strictly returns historical candles up to $T-1$ (`2026-11-17`). For the 4 completed sessions (Nov 12, 13, 16, 17), this endpoint returns exactly 300 bars per instrument.
  2. `/v3/historical-candle/intraday/{instrument_key}/minutes/5`: Serves current session candles ($T = 2026-11-18$). This endpoint returned exactly 75 bars per instrument.
- **Solution:** The recovery pipeline queries both endpoints, deduplicates records by authoritative timestamp, and orders them strictly descending, matching the provider's standard schema.

### C. Chunk Continuity Architecture
- Historical evaluation chunks are sequenced as:
  - `chunk_16`: `2026-10-28` to `2026-11-03` (Block 2 / Block 3 bridge)
  - `chunk_17`: `2026-11-04` to `2026-11-11` (Block 3 holding period)
  - `chunk_18`: `2026-11-12` to `2026-11-18` (Block 4 holding period)
- Storing the recovered data as `chunk_18` preserves linear, contiguous chunk numbering across the historical data repository.

---

## 3. Ingestion Manifest & Cryptographic Registration

| Symbol | Instrument Key | Total Bars | Start Timestamp | End Timestamp | Entry Ref (Open) | Exit Ref (Close) | Gross Return | Chunk SHA-256 |
| :--- | :--- | :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| **NIFTY 50** | `NSE_INDEX|Nifty 50` | 375 | `2026-11-12T09:15:00+05:30` | `2026-11-18T15:25:00+05:30` | ₹25213.50 | ₹25227.95 | +0.06% | `fb4b03694aacc8e3...` |
| **AXISBANK** | `NSE_EQ|INE238A01034` | 375 | `2026-11-12T09:15:00+05:30` | `2026-11-18T15:25:00+05:30` | ₹1338.50 | ₹1360.00 | +1.61% | `a49338eab034de65...` |
| **BHARTIARTL** | `NSE_EQ|INE397D01024` | 375 | `2026-11-12T09:15:00+05:30` | `2026-11-18T15:25:00+05:30` | ₹2094.00 | ₹2132.00 | +1.81% | `4dced6fb7c3d7ab2...` |
| **HDFCBANK** | `NSE_EQ|INE040A01034` | 375 | `2026-11-12T09:15:00+05:30` | `2026-11-18T15:25:00+05:30` | ₹803.00 | ₹808.15 | +0.64% | `8964677997698efd...` |
| **ICICIBANK** | `NSE_EQ|INE090A01021` | 375 | `2026-11-12T09:15:00+05:30` | `2026-11-18T15:25:00+05:30` | ₹1577.10 | ₹1601.30 | +1.53% | `9fdaf369de96fa11...` |
| **INFY** | `NSE_EQ|INE009A01021` | 375 | `2026-11-12T09:15:00+05:30` | `2026-11-18T15:25:00+05:30` | ₹1145.00 | ₹1108.80 | -3.16% | `14644f5bacbf5d85...` |
| **ITC** | `NSE_EQ|INE154A01025` | 375 | `2026-11-12T09:15:00+05:30` | `2026-11-18T15:25:00+05:30` | ₹287.40 | ₹296.60 | +3.20% | `f111397db83fe5b2...` |
| **LT** | `NSE_EQ|INE018A01030` | 375 | `2026-11-12T09:15:00+05:30` | `2026-11-18T15:25:00+05:30` | ₹4210.00 | ₹4159.00 | -1.21% | `9cc24d729ee326d2...` |
| **RELIANCE** | `NSE_EQ|INE002A01018` | 375 | `2026-11-12T09:15:00+05:30` | `2026-11-18T15:25:00+05:30` | ₹1335.40 | ₹1363.00 | +2.07% | `b031b29425467322...` |
| **SBIN** | `NSE_EQ|INE062A01020` | 375 | `2026-11-12T09:15:00+05:30` | `2026-11-18T15:25:00+05:30` | ₹1062.00 | ₹1135.00 | +6.87% | `3273c9987ea05d12...` |
| **TCS** | `NSE_EQ|INE467B01029` | 375 | `2026-11-12T09:15:00+05:30` | `2026-11-18T15:25:00+05:30` | ₹2442.00 | ₹2379.50 | -2.56% | `62c74a3538c88471...` |

---

## 4. Governance & Protocol Compliance

1. **`OBSERVATION_ONLY=true` & `STOCK_BOT_LIVE_BROKER_ENABLED=false`:**  
   Strictly enforced. All operations were limited to market data retrieval and retrospective telemetry reconciliation. Zero broker orders generated.
2. **`PRICE_REFERENCE_ONLY` Execution Classification:**  
   Entry and exit prices are recorded solely as theoretical reference prices for candidate model evaluation.
3. **Candidate Model Immutability:**  
   All 5 candidate model artifacts remain frozen with unchanged SHA-256 hashes. Zero model retraining, recalibration, or threshold tuning.
4. **40 Independent Prospective Blocks Requirement:**  
   Block 4 data recovery provides complete authentic evidence. Model promotion remains **CATEGORICALLY BLOCKED** until all 40 independent blocks are settled.
