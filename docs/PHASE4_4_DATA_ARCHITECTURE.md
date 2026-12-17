# STOCK_BOT — Phase 4.4: Data Architecture & Storage Specification

**Document ID:** `DOC-PHASE4-4-DATA-ARCH-001`  
**Date:** 2026-11-15  
**Author:** Principal Quantitative Researcher, Financial Data Architect, and ML Systems Engineer  
**Status:** Authoritative Architectural Standard  

---

## 1. Architectural Principles & Invariants

STOCK_BOT's historical market data architecture is built on five core principles:

1. **Raw Data Immutability:** Raw daily Bhavcopy files and exchange circulars are strictly write-once, read-only. No adjustment or cleaning is ever applied in-place to raw source records.
2. **Point-in-Time Integrity (Zero Lookahead):** All universe membership queries, corporate action adjustments, and feature calculations operate strictly on information known and effective as of the observation date $t$.
3. **Survivorship Bias Elimination:** The research universe is constructed from historical reconstitution notices across time, capturing companies that were subsequently delisted, merged, or demoted.
4. **Dual Series Separation:**
   - **`PRICE_RETURN` Series:** Adjusts exclusively for non-cash capital restructuring events (splits, bonus issues, rights issues, and spinoffs/demergers). Cash dividends are left unadjusted to reflect actual cash balance accounting in equity delivery accounts.
   - **`TOTAL_RETURN` Series:** Reinvests all cash dividends on ex-dates in addition to capital restructuring events, matching institutional total return benchmarks.
5. **Cryptographic Provenance:** Every certified dataset and reference circular is bound to a SHA-256 hash.

---

## 2. Directory Layout & Storage Hierarchy

```
data/
├── raw/                              # Immutable primary source archives
├── reference/
│   └── nse/
│       ├── bhavcopy/                 # Official NSE daily Bhavcopy zip archives
│       ├── corporate_actions/        # Manifest, raw circular JSONs, and dividend records
│       │   ├── manifest.json
│       │   └── raw_circulars/        # 18 official NSE circulars with PDF provenance
│       ├── index_reconstitution/     # NIFTY 50 point-in-time ledgers (v1 to v4)
│       │   ├── manifest.json
│       │   ├── nifty50_point_in_time_ledger_v4.json
│       │   └── raw_evidence/         # 22 official NSE press release JSONs
│       └── sector_membership/        # Sector classification records
├── lake/
│   └── normalized/
│       └── daily/                    # 201 quarterly/annual unadjusted Parquet partitions
├── processed/
│   └── phase4_4_daily_pilot10_adjusted.parquet   # 26,670 corporate-action-adjusted bars
└── certified/
    ├── derived_adjusted_daily_pilot_v2.parquet   # 4,920 fully certified pilot bars (2016-19)
    └── phase4_4_certification_manifest.json     # Master cryptographic certification manifest
```

---

## 3. Schema Specifications

### 3.1 Normalized & Adjusted Daily Parquet Schema (`phase4_4_daily_pilot10_adjusted.parquet`)

```
Field Name                Type        Description
--------------------------------------------------------------------------------------------------
date                      DATETIME    Trading date (midnight UTC)
symbol                    STRING      NSE equity ticker symbol (e.g., 'TCS', 'HDFCBANK')
isin                      STRING      12-character International Securities Identification Number
open                      DOUBLE      Raw unadjusted opening price (INR)
high                      DOUBLE      Raw unadjusted highest traded price (INR)
low                       DOUBLE      Raw unadjusted lowest traded price (INR)
close                     DOUBLE      Raw unadjusted official closing price (INR)
volume                    INT64       Raw executed trading volume (shares)
adj_open                  DOUBLE      Backward corporate-action adjusted open price (INR)
adj_high                  DOUBLE      Backward corporate-action adjusted high price (INR)
adj_low                   DOUBLE      Backward corporate-action adjusted low price (INR)
adj_close                 DOUBLE      Backward corporate-action adjusted closing price (INR)
adj_volume                DOUBLE      Adjusted share volume (volume / adjustment_factor)
adjustment_factor         DOUBLE      Cumulative multiplicative backward price factor (<= 1.0)
corporate_action_flag     BOOLEAN     True if session is an ex-corporate-action date
return_series_type        STRING      'PRICE_RETURN' or 'TOTAL_RETURN'
adjustment_version        STRING      Canonical pipeline version ('CA_ENGINE_V4_4')
```

### 3.2 Point-in-Time Index Reconstitution Schema (`nifty50_point_in_time_ledger_v4.json`)

```json
{
  "index_id": "NIFTY_50",
  "version": "4.0",
  "target_horizon": { "start": "2016-01-01", "end": "2026-10-15" },
  "interval_convention": "[effective_from, effective_to) (half-open)",
  "intervals_count": 81,
  "events_count": 112,
  "intervals": [
    {
      "symbol": "CAIRN",
      "isin": "INE910H01017",
      "index_id": "NIFTY_50",
      "effective_from": "2016-01-01",
      "effective_to": "2016-04-01",
      "source_doc_ref": "NSE/IND/PRS/2016-02-22",
      "source_file_sha256": "d75865d0e20d6b1bf69907cabb620d7a6ad528a9fb268a9f7add4cc9e78d0fbb",
      "verification_status": "VERIFIED"
    }
  ]
}
```

---

## 4. Corporate Action Processing Engine (`CorporateActionsEngine`)

The engine (`market/data/historical/corporate_actions_engine.py`) implements mathematical transformations for corporate actions:

### 4.1 Stock Split Formula
$$\text{Factor} = \frac{\text{Face Value}_{\text{new}}}{\text{Face Value}_{\text{old}}} = \frac{N_{\text{old}}}{N_{\text{new}}}$$

### 4.2 Bonus Issue Formula
$$\text{Factor} = \frac{N_{\text{existing}}}{N_{\text{existing}} + N_{\text{bonus}}}$$

### 4.3 Cash Dividend Reinvestment Formula (Total Return)
$$\text{Factor} = \frac{P_{\text{cum}} - \text{Dividend}}{P_{\text{cum}}}$$
*(Under `PRICE_RETURN`, Factor = 1.0)*

### 4.4 Rights Issue Theoretical Ex-Rights Price (TERP) Formula
$$\text{TERP} = \frac{N_{\text{old}} \cdot P_{\text{cum}} + N_{\text{rights}} \cdot P_{\text{issue}}}{N_{\text{old}} + N_{\text{rights}}}$$
$$\text{Factor} = \frac{\text{TERP}}{P_{\text{cum}}}$$

### 4.5 Demerger / Spinoff Formula
$$\text{Factor} = \frac{P_{\text{cum}} - P_{\text{discovered}}}{P_{\text{cum}}} \quad \text{or} \quad \text{Factor} = 1.0 - \text{Cost Allocation Ratio}$$

### 4.6 Cumulative Backward Multiplier
For any historical date $t < \text{ex\_date}$:
$$F_t = \prod_{\text{ex\_date}_k > t} \text{Factor}_k$$
All historical prices prior to $t$ are multiplied by $F_t$, while volume is divided by $F_t$ to preserve gross transaction value ($P \times V = \text{Turnover}$).

---

## 5. Point-in-Time Universe Engine (`PointInTimeUniverseEngine`)

The engine provides point-in-time index constituent queries:
- **Half-Open Interval:** A stock is an active index constituent on date $d$ if and only if $\text{effective\_from} \le d < \text{effective\_to}$.
- **Zero Lookahead:** Future reconstitutions announced prior to effective dates are quarantined until their official effective date.
- **Historical Constituency:** Covers 79 unique historical members across 2016–2026.
