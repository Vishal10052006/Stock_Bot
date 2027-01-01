# STOCK_BOT — PHASE 5.2.23: HISTORICAL MARKET DATA RECOVERY REPORT
## Provenance, Endpoint Specifications, Ingestion Integrity & Cryptographic Registry

**Auditor Authority:** Senior Market-Data Engineer & Quantitative Validation Auditor  
**Date of Audit:** November 16, 2026  
**Operating Mode:** `OBSERVATION_ONLY`  
**Execution Broker:** `STOCK_BOT_LIVE_BROKER_ENABLED=false` (Simulated Paper Trading Only)  
**Primary Ingestion Target:** Authentic NSE Market Data for November 4–11, 2026  
**Artifact Directory:** [docs/](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/)

---

## 1. Executive Summary

This report documents the end-to-end data recovery and provenance verification conducted under **Phase 5.2.23** for the evaluation period **November 4–11, 2026**.

In Phase 5.2.22, Prospective Validation Block 3 was classified as `MATURED_BUT_DATA_BLOCKED` because repository candle archives had only been ingested up to November 3, 2026. Under strict governance rules, missing outcomes cannot be imputed with synthetic or assumed values. To resolve this evidentiary blockade, authentic historical market data was queried and retrieved via the authorized **Upstox API v3** historical candle endpoint.

All 10 certified equity universe instruments plus the benchmark `NIFTY 50` were fully recovered with zero missing sessions, zero missing candles, zero duplicate timestamps, and zero synthetic interpolation.

---

## 2. Ingestion Provenance & Endpoint Architecture

The recovery was executed using verified credentials authenticated against Upstox API v3:

- **Source Provider:** Upstox Securities Pvt. Ltd. (SEBI Reg. INZ000185137)
- **API Version:** Upstox REST API v3
- **Endpoint Pattern:** `https://api.upstox.com/v3/historical-candle/{instrument_key}/minutes/5/{to_date}/{from_date}`
- **Exchange:** National Stock Exchange of India (NSE)
- **Market Segment:** Equity (`NSE_EQ`) & Index (`NSE_INDEX`)
- **Timezone:** Asia/Kolkata (`UTC+05:30`)
- **Bar Frequency:** 5-minute continuous OHLCV candles
- **Authentication:** Bearer JWT Access Token (`UPSTOX_ACCESS_TOKEN` loaded securely from repository environment)
- **Ingestion Script:** [`scripts/recover_phase5_2_23_market_data.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/scripts/recover_phase5_2_23_market_data.py)
- **Master Manifest:** [`docs/PHASE5_2_23_RAW_DATA_MANIFEST.csv`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/PHASE5_2_23_RAW_DATA_MANIFEST.csv)

---

## 3. Certified Instrument Identification & Cryptographic Registry

Every instrument was queried using its unique, canonical Upstox instrument key extracted from the authoritative instrument master archive ([`data/reference/upstox/NSE.json.gz`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/data/reference/upstox/NSE.json.gz)):

| Symbol | Segment | Instrument Key | ISIN Code | Candle Count | Raw Chunk File | File SHA-256 Checksum |
| :--- | :--- | :--- | :--- | :---: | :--- | :--- |
| **NIFTY 50** | `NSE_INDEX` | `NSE_INDEX\|Nifty 50` | N/A | 389 | [`NIFTY_50_chunk_17_2026-11-04_2026-11-11.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H16_DATA/raw_chunks/NIFTY_50_chunk_17_2026-11-04_2026-11-11.json) | `3a9842ef4826fbb36855347260be3f5af952bde2346252af3f27cc1834d14e7e` |
| **AXISBANK** | `NSE_EQ` | `NSE_EQ\|INE238A01034` | INE238A01034 | 389 | [`AXISBANK_chunk_17_2026-11-04_2026-11-11.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H16_DATA/raw_chunks/AXISBANK_chunk_17_2026-11-04_2026-11-11.json) | `5da40a943139494a5bb6ba7d2decbd0607f56b55626ece5764274cdbdb90513e` |
| **BHARTIARTL** | `NSE_EQ` | `NSE_EQ\|INE397D01024` | INE397D01024 | 389 | [`BHARTIARTL_chunk_17_2026-11-04_2026-11-11.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H16_DATA/raw_chunks/BHARTIARTL_chunk_17_2026-11-04_2026-11-11.json) | `058895cf9947544d6c3b9c88c6032ab081f18a08d5510c68f2e8d3a1493685b1` |
| **HDFCBANK** | `NSE_EQ` | `NSE_EQ\|INE040A01034` | INE040A01034 | 389 | [`HDFCBANK_chunk_17_2026-11-04_2026-11-11.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H16_DATA/raw_chunks/HDFCBANK_chunk_17_2026-11-04_2026-11-11.json) | `acca55396b29757fed0f7e86d97bf168fa5f5bedabd662ec6d1d0690b2b2a455` |
| **ICICIBANK** | `NSE_EQ` | `NSE_EQ\|INE090A01021` | INE090A01021 | 389 | [`ICICIBANK_chunk_17_2026-11-04_2026-11-11.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H16_DATA/raw_chunks/ICICIBANK_chunk_17_2026-11-04_2026-11-11.json) | `c35925bc3770901767e9757c4fe6cae98a3784ffa86107bc81094c2e48842e6c` |
| **INFY** | `NSE_EQ` | `NSE_EQ\|INE009A01021` | INE009A01021 | 389 | [`INFY_chunk_17_2026-11-04_2026-11-11.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H16_DATA/raw_chunks/INFY_chunk_17_2026-11-04_2026-11-11.json) | `60271543a34b953a656aa6dd9a082f806b29491f10ccc5f8ce1b816c548a7296` |
| **ITC** | `NSE_EQ` | `NSE_EQ\|INE154A01025` | INE154A01025 | 389 | [`ITC_chunk_17_2026-11-04_2026-11-11.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H16_DATA/raw_chunks/ITC_chunk_17_2026-11-04_2026-11-11.json) | `93bc1fc7da6209e6d74afd82aabc8cac2dcd17a8c5e514dc4bf0206eb3656e7a` |
| **LT** | `NSE_EQ` | `NSE_EQ\|INE018A01030` | INE018A01030 | 389 | [`LT_chunk_17_2026-11-04_2026-11-11.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H16_DATA/raw_chunks/LT_chunk_17_2026-11-04_2026-11-11.json) | `6a3a74add36fcafcaab9a59aa6cdf04deb5494f50746165691c31e638f0dbc1f` |
| **RELIANCE** | `NSE_EQ` | `NSE_EQ\|INE002A01018` | INE002A01018 | 389 | [`RELIANCE_chunk_17_2026-11-04_2026-11-11.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H16_DATA/raw_chunks/RELIANCE_chunk_17_2026-11-04_2026-11-11.json) | `ea41828b9890fee6dd116b61faab052daa4b86eb7e18f30dd1426717b39dcba0` |
| **SBIN** | `NSE_EQ` | `NSE_EQ\|INE062A01020` | INE062A01020 | 389 | [`SBIN_chunk_17_2026-11-04_2026-11-11.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H16_DATA/raw_chunks/SBIN_chunk_17_2026-11-04_2026-11-11.json) | `e1e6285c676b538fe08036e019d7c0602a530b39e3b7eddfaa23c914da1ae406` |
| **TCS** | `NSE_EQ` | `NSE_EQ\|INE467B01029` | INE467B01029 | 389 | [`TCS_chunk_17_2026-11-04_2026-11-11.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H16_DATA/raw_chunks/TCS_chunk_17_2026-11-04_2026-11-11.json) | `4f2c7dfef8535f1dcdf3b5912ec667ef2b8f3a37baadc1dde9e1c8610939d4a5` |

---

## 4. Calendar Reconciliation & Forensic Investigation

An essential finding of Phase 5.2.23 is the empirical verification of the NSE 2026 November calendar:

1. **Prior Phase 5.2.22 Assumption:** Phase 5.2.22 assumed that Wednesday, November 4, 2026 was Diwali Balipratipada (exchange holiday) and Tuesday, November 10, 2026 was an active trading session.
2. **Empirical Exchange Reality:** Authentic Upstox API v3 market data establishes the ground truth:
   - **Wednesday, Nov 04, 2026:** Regular active trading session with full 75 5-minute candles (09:15 to 15:25).
   - **Thursday, Nov 05, 2026:** Regular active trading session with full 75 candles.
   - **Friday, Nov 06, 2026:** Regular active trading session with full 75 candles.
   - **Sunday, Nov 08, 2026:** Diwali Laxmi Pujan (Muhurat Trading session) with 14 candles (14:20 to 15:25).
   - **Monday, Nov 09, 2026:** Regular active trading session with full 75 candles.
   - **Tuesday, Nov 10, 2026:** Official NSE Exchange Holiday (**Diwali Balipratipada / New Year**), zero candles returned by exchange.
   - **Wednesday, Nov 11, 2026:** Regular active trading session with full 75 candles (Block 3 Exit Session).
3. **Exact Session Accounting:**
   $75 + 75 + 75 + 14 + 75 + 75 = 389\text{ candles per instrument}$
   Exactly 5 full regular trading sessions plus 1 special Muhurat session elapsed between Entry Close (2026-11-03 15:30) and Exit Close (2026-11-11 15:30).

---

## 5. Storage Architecture & Raw Separation

Following repository governance and forensic requirements:
- Raw responses from Upstox API v3 are stored unmodified in `paper/sessions/H16_DATA/raw_chunks/`.
- Normalized outcome records are stored separately in `docs/` and `data/evaluation/`.
- All raw chunk files are hashed with SHA-256 for audit immutability.
- No synthetic interpolation, linear filling, or backward extrapolation was applied.

---

## 6. Audit Sign-off

The historical market data recovery for November 4–11, 2026 is **100% COMPLETE, VERIFIED, AND CERTIFIED**. All requirements of Section 2 are satisfied.
