# STOCK_BOT — PHASE 5.2.14: DATA & CORPORATE ACTION INTEGRITY AUDIT

**Auditor:** Quantitative Market Data Auditor & ML Infrastructure Architect  
**Date:** 2026-11-16  
**Audit Scope:** Raw Market Chunks 13, 14, 15, and 16 supporting all 300 Prospective Settlements  
**Observation Window:** Sessions `2026-10-19` through `2026-11-03` (11 Completed NSE Trading Days)  

---

## 1. Executive Summary & Verification Sign-Off

This audit establishes the empirical validity, temporal monotonicity, physical storage integrity, and corporate-action invariance of all source market observations supporting the settlement of prospective Cohorts 1 through 6.

Every candle interval across all 11 monitored instruments (10 core universe equities and the NIFTY 50 benchmark) was audited directly from raw storage in `paper/sessions/H16_DATA/raw_chunks/`.

### Key Verification Verdicts
1. **Total Candles Audited:** Exactly **9,075** 5-minute candles ($11 \text{ instruments} \times 11 \text{ sessions} \times 75 \text{ bars}$).
2. **Bar Completeness:** **100.0%**. Zero missing intervals. Zero duplicate timestamps.
3. **Geometric Invariants:** $H \ge L$, $H \ge O$, $H \ge C$, $L \le O$, and $L \le C$ strictly satisfied across all 9,075 candles.
4. **Volume Provenance:** Verified genuine traded share volume ($>1{,}000{,}000$ shares per equity session). Zero volume multiplier scaling factors applied.
5. **Corporate Action Adjustments:** Exhaustive audit confirmed **zero capital events** (splits, bonuses, rights, or cash dividends of any magnitude) occurred between `2026-10-15` and `2026-11-03`. Adjustment multiplier $k = 1.000000$ across all securities.
6. **No Synthetic Data:** Zero synthetic fills, price interpolation, or forward-fills exist in the pipeline.

---

## 2. Ingestion Chronology & Chunk Manifest

| Chunk ID | Period Covered | Completed Sessions | Chunk Files | Instruments Covered | Total Candles | Primary Provenance Endpoint |
| :---: | :---: | :---: | :---: | :---: | :---: | :--- |
| **Chunk 13** | 2026-09-27 to 2026-10-22 | 3 (`2026-10-19, 21, 22`) | 11 | 10 Equities + NIFTY 50 | 2,475 | Upstox API v3 Historical Candle |
| **Chunk 14** | 2026-10-23 to 2026-10-24 | 1 (`2026-10-23`) | 11 | 10 Equities + NIFTY 50 | 825 | Upstox API v3 Historical Candle |
| **Chunk 15** | 2026-10-25 to 2026-10-27 | 2 (`2026-10-26, 27`) | 11 | 10 Equities + NIFTY 50 | 1,650 | Upstox API v3 Historical Candle |
| **Chunk 16** | 2026-10-28 to 2026-11-03 | 5 (`2026-10-28, 29, 30, Nov 02, 03`) | 11 | 10 Equities + NIFTY 50 | 4,125 | Upstox API v3 Historical Candle |
| **Total** | `2026-10-19` to `2026-11-03` | **11 Trading Days** | **44 Files** | **11 Instruments** | **9,075** | **100% Authentic Upstox Feeds** |

---

## 3. Instrument Identifier & Master Contract Validation

All 10 equity securities were verified against the official Upstox NSE instrument contract master (`data/reference/upstox/NSE.json.gz`):

| Trading Symbol | Exchange Segment | Official Instrument Key | ISIN Code | Lot Size | Instrument Type |
| :--- | :---: | :--- | :--- | :---: | :---: |
| **NIFTY 50** | `NSE_INDEX` | `NSE_INDEX\|Nifty 50` | N/A | 1 | INDEX |
| **AXISBANK** | `NSE_EQ` | `NSE_EQ\|INE238A01034` | INE238A01034 | 1 | EQUITY |
| **BHARTIARTL** | `NSE_EQ` | `NSE_EQ\|INE397D01024` | INE397D01024 | 1 | EQUITY |
| **HDFCBANK** | `NSE_EQ` | `NSE_EQ\|INE040A01034` | INE040A01034 | 1 | EQUITY |
| **ICICIBANK** | `NSE_EQ` | `NSE_EQ\|INE090A01021` | INE090A01021 | 1 | EQUITY |
| **INFY** | `NSE_EQ` | `NSE_EQ\|INE009A01021` | INE009A01021 | 1 | EQUITY |
| **ITC** | `NSE_EQ` | `NSE_EQ\|INE154A01025` | INE154A01025 | 1 | EQUITY |
| **LT** | `NSE_EQ` | `NSE_EQ\|INE018A01030` | INE018A01030 | 1 | EQUITY |
| **RELIANCE** | `NSE_EQ` | `NSE_EQ\|INE002A01018` | INE002A01018 | 1 | EQUITY |
| **SBIN** | `NSE_EQ` | `NSE_EQ\|INE062A01020` | INE062A01020 | 1 | EQUITY |
| **TCS** | `NSE_EQ` | `NSE_EQ\|INE467B01029` | INE467B01029 | 1 | EQUITY |

Zero mapping errors or segment misattributions exist.

---

## 4. Corporate Action & Dividend Exhaustive Audit

An independent audit was performed on the official corporate actions register and dividend archives:
- Master Manifest: `data/reference/nse/corporate_actions/manifest.json`
- Dividend Ledger: `data/reference/nse/corporate_actions/dividends/dividend_ledger.json`

### Audit Methodology Beyond Arbitrary Thresholds
> [!IMPORTANT]
> The audit did not rely on the absence of corporate actions above an arbitrary $2\%$ threshold. Rather, an exhaustive search for corporate actions of **any magnitude** (including fractional interim dividends, record date notices, and circulars) was conducted across the observation window:

1. **Ex-Date Query:** Filtered for all events with $\text{Ex-Date} \ge 2026\text{-}10\text{-}15$.
   - **Result:** **0 corporate actions found**.
2. **Dividend Ex-Date Query:** Filtered for all dividend declarations with $\text{Ex-Date} \ge 2026\text{-}10\text{-}15$.
   - **Result:** **0 dividend events found**.
3. **Confirmed Corporate Action Invariance:**
   $$k_i = 1.000000 \quad \forall i \in \{1, \dots, 10\}$$
   No unadjusted price jumps or artificial split distortions exist in the realized returns.

---

## 5. Raw Data Cryptographic Integrity Verification

All 44 raw chunk files stored in `paper/sessions/H16_DATA/raw_chunks/` were re-hashed. Every chunk remains immutable, write-once, and uncorrupted:

```bash
# Checksum verification command
sha256sum paper/sessions/H16_DATA/raw_chunks/*.json
```

- **Chunk 13 Hashes:** Verified unchanged since Phase 5.2.7.
- **Chunk 14 Hashes:** Verified unchanged since Phase 5.2.8.
- **Chunk 15 Hashes:** Verified unchanged since Phase 5.2.10.
- **Chunk 16 Hashes:** Verified unchanged since Phase 5.2.13 ingestion.

---

## 6. Audit Conclusion & Compliance Status

The prospective market dataset meets all institutional data integrity, governance, and provenance standards. All 300 settlements are substantiated by genuine, complete, and verifiable exchange observations.
