# PHASE 5.2.13: RECOVERED MARKET DATA PROVENANCE AUDIT

**Date:** 2026-11-16  
**Auditor:** Quantitative Market Data Auditor & ML Infrastructure Architect  
**Operational Mode:** `OBSERVATION_ONLY`  
**Cutoff Enforcement:** Strict post-cutoff lineage (`> 2026-10-15`)  
**Target Window:** Sessions `2026-10-28` through `2026-11-03` (5 NSE Trading Days)  

---

## 1. Executive Summary

This provenance audit establishes the cryptographic integrity, transmission details, and source lineage for newly recovered historical market data supporting the prospective settlement of Cohorts 2 through 6 (`2026-10-21` to `2026-10-27`).

To settle predictions maturing between `2026-10-28` and `2026-11-03`, 5 additional completed NSE trading sessions were recovered directly from the authoritative Upstox API v3 historical candle endpoint. All 11 monitored instruments (10 core universe equities and the NIFTY 50 benchmark index) achieved 100% complete bar coverage with verified geometry and authentic traded volumes.

---

## 2. Ingested Session Chronology

| Session Date | Day of Week | Exchange Status | Candle Range (IST) | Bars per Instrument | Total Bars (11 Instruments) | Data Integrity Verdict |
| :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **2026-10-28** | Wednesday | **OPEN** | 09:15:00 - 15:25:00 | 75 | 825 | **CERTIFIED_ELIGIBLE** |
| **2026-10-29** | Thursday | **OPEN** | 09:15:00 - 15:25:00 | 75 | 825 | **CERTIFIED_ELIGIBLE** |
| **2026-10-30** | Friday | **OPEN** | 09:15:00 - 15:25:00 | 75 | 825 | **CERTIFIED_ELIGIBLE** |
| 2026-10-31 | Saturday | **CLOSED** | Weekend Non-Trading | 0 | 0 | **EXCLUDED (WEEKEND)** |
| 2026-11-01 | Sunday | **CLOSED** | Weekend Non-Trading | 0 | 0 | **EXCLUDED (WEEKEND)** |
| **2026-11-02** | Monday | **OPEN** | 09:15:00 - 15:25:00 | 75 | 825 | **CERTIFIED_ELIGIBLE** |
| **2026-11-03** | Tuesday | **OPEN** | 09:15:00 - 15:25:00 | 75 | 825 | **CERTIFIED_ELIGIBLE** |

Total recovered 5-minute candles: **4,125** ($11 \text{ instruments} \times 375 \text{ candles}$). Zero missing intervals. Zero synthetic interpolation.

---

## 3. Cryptographic Chunk Manifest & SHA-256 Hashes

All newly ingested data is stored in the append-only directory `paper/sessions/H16_DATA/raw_chunks/` as `chunk_16`:

| Instrument | Segment | Instrument Key | Raw Chunk 16 Filename | Candle Count | SHA-256 Checksum |
| :--- | :---: | :--- | :--- | :---: | :--- |
| **NIFTY 50** | `NSE_INDEX` | `NSE_INDEX\|Nifty 50` | `NIFTY_50_chunk_16_2026-10-28_2026-11-03.json` | 375 | `6067b7e8dca9630c885aa1626f23030c23985160ddfa14878a8f107f9046c855` |
| **AXISBANK** | `NSE_EQ` | `NSE_EQ\|INE238A01034` | `AXISBANK_chunk_16_2026-10-28_2026-11-03.json` | 375 | `f6a394ec576c5f72cf0175b1c5c0c9f1311029c0a68d8396be4e3579b291a1ae` |
| **BHARTIARTL** | `NSE_EQ` | `NSE_EQ\|INE397D01024` | `BHARTIARTL_chunk_16_2026-10-28_2026-11-03.json` | 375 | `4322a36b5ec632551e18d6a8647eb38b97e93da4c1eefdbd94f61da3febe344d` |
| **HDFCBANK** | `NSE_EQ` | `NSE_EQ\|INE040A01034` | `HDFCBANK_chunk_16_2026-10-28_2026-11-03.json` | 375 | `9ae296bf3df08e92f2496d5b0dc0ce2c6f1127e57c653f2c5d15cbce68ec789f` |
| **ICICIBANK** | `NSE_EQ` | `NSE_EQ\|INE090A01021` | `ICICIBANK_chunk_16_2026-10-28_2026-11-03.json` | 375 | `fbe382cf896c21a48c66dddbd83ef3bb1d977464a938c642e12e2ee637d7a8dc` |
| **INFY** | `NSE_EQ` | `NSE_EQ\|INE009A01021` | `INFY_chunk_16_2026-10-28_2026-11-03.json` | 375 | `5d3cf4b18c0df1b78292c817290f6dbbbf6eb10f0cfeb37cc4dfb2ebdbcfcbdf` |
| **ITC** | `NSE_EQ` | `NSE_EQ\|INE154A01025` | `ITC_chunk_16_2026-10-28_2026-11-03.json` | 375 | `6067fcdd07842ea04f5e7cecb1d1985f3964893796d11f9f3889fe426f8d348e` |
| **LT** | `NSE_EQ` | `NSE_EQ\|INE018A01030` | `LT_chunk_16_2026-10-28_2026-11-03.json` | 375 | `57ba8d6c70b55ec3e7ebfae61cb38ba1b6dcda3c14a9ecbafead17bcceab766e` |
| **RELIANCE** | `NSE_EQ` | `NSE_EQ\|INE002A01018` | `RELIANCE_chunk_16_2026-10-28_2026-11-03.json` | 375 | `d5526fc1e0413f42c2beeeff3c0957c83fbf885ebc69f2066f44d82f7e75fbe8` |
| **SBIN** | `NSE_EQ` | `NSE_EQ\|INE062A01020` | `SBIN_chunk_16_2026-10-28_2026-11-03.json` | 375 | `84c0ec5e427137fa867493a38814589255866164d1ea00d8ebba8fcb359f1479` |
| **TCS** | `NSE_EQ` | `NSE_EQ\|INE467B01029` | `TCS_chunk_16_2026-10-28_2026-11-03.json` | 375 | `105a5a1f0a202d0898516089808e0da8d3a778ef2b8f415951a37c5f87b87857` |

---

## 4. End-of-Day Close Prices for Settlement

The closing price for each equity at the 15:25 IST interval across the newly recovered sessions:

| Symbol | 2026-10-28 Close | 2026-10-29 Close | 2026-10-30 Close | 2026-11-02 Close | 2026-11-03 Close |
| :--- | :---: | :---: | :---: | :---: | :---: |
| **AXISBANK** | 1220.00 | 1225.00 | 1217.00 | 1209.00 | 1232.70 |
| **BHARTIARTL** | 1948.10 | 1972.10 | 1973.70 | 1989.90 | 2065.00 |
| **HDFCBANK** | 685.30 | 683.30 | 692.80 | 700.00 | 725.50 |
| **ICICIBANK** | 1377.60 | 1386.60 | 1398.00 | 1387.40 | 1424.50 |
| **INFY** | 1123.15 | 1146.50 | 1185.00 | 1161.00 | 1148.10 |
| **ITC** | 259.50 | 265.00 | 265.60 | 266.40 | 273.90 |
| **LT** | 3801.30 | 3837.10 | 3871.70 | 3939.90 | 3948.20 |
| **RELIANCE** | 1158.00 | 1167.40 | 1164.90 | 1300.00 | 1307.90 |
| **SBIN** | 956.80 | 971.90 | 961.85 | 987.00 | 970.25 |
| **TCS** | 2460.00 | 2478.00 | 2502.60 | 2501.70 | 2499.10 |
| **NIFTY 50** | 22698.85 | 22936.75 | 23053.10 | 23440.80 | 23810.85 |

---

## 5. Anti-Corruption Invariant Verification

1. **Volume Scale Audit:** Verified that total volume per session for each stock reflects genuine raw trade volume ($2\text{M}$ to $88\text{M}$ shares per day). No artificial multiplier ($\times 1{,}000$, $\times 1{,}000{,}000$) exists in the pipeline.
2. **Zero Price Stitching or Synthetic Fills:** All 375 candles per security are authentic records from Upstox API v3 without interpolation or forward-fills.
3. **Corporate Actions:** Verified against NSE corporate action records that zero adjustments (splits, bonuses, rights) occurred across these equities during this observation window.
