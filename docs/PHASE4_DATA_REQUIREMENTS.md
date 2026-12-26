# STOCK_BOT — Phase 4: Historical Daily Data Requirements Specification

**Document ID:** `DOC-PHASE4-DATA-REQ-001`  
**Date:** 2026-11-15  
**Role:** Principal Quantitative Researcher, Market Risk Architect, and Financial ML Systems Engineer  
**Status:** Authoritative Specification for Universe Expansion  

---

## 1. Objective & Scope

Phase 4 research demonstrated that multi-day swing trading (1 to 5-day holding periods) successfully overcomes the catastrophic friction drag of 5-minute intraday trading by expanding gross price movement to 269 bps MFE. However, the existing certified daily dataset is restricted to 5 large-cap equities across 2016–2019 (4,920 bars).

This document specifies the exact data engineering requirements, corporate action adjustment standards, universe criteria, and schema invariants necessary to expand the historical daily dataset for statistically certified swing model research and out-of-sample walk-forward validation across the full 2016–2026 decade.

---

## 2. Universe Definition & Target Equities

### 2.1 Target Universes
1. **Tier 1 (NIFTY 50 Point-in-Time):** Liquid large-cap benchmark (50 stocks + historical exits).
2. **Tier 2 (NIFTY Next 50 Point-in-Time):** Mid/large cap high-beta swing universe (50 stocks + historical exits).
3. **Total Coverage Requirement:** ~120 unique equity symbols point-in-time.

### 2.2 Survivorship Bias Control
- Backtests must **not** evaluate only current index constituents (survivorship bias artificially inflates historical returns by 1.5% to 3.0% annualized).
- The historical dataset must include stocks that were removed or delisted between 2016 and 2026 (e.g., YESBANK, INFRATEL, ZEEL, VEDL, GAIL, IBULHSGFIN, ADANITRANS during their index tenure).

---

## 3. Required Historical Time Horizon & Regime Coverage

| Market Era | Date Range | Regime Characteristics | Research Imperative |
| :--- | :--- | :--- | :--- |
| **Era 1: Structural Reforms** | 2016-01-01 to 2017-12-31 | Demonetization, GST rollout, post-recapitalization rally | Tests macro shock absorption |
| **Era 2: Midcap Bear & IL&FS** | 2018-01-01 to 2019-12-31 | IL&FS NBFC credit crisis, corporate tax cuts, severe breadth divergence | Tests momentum failure & chop resilience |
| **Era 3: COVID-19 Shock** | 2020-01-01 to 2020-12-31 | Unprecedented volatility, -40% crash, historic V-shaped recovery | Tests tail-risk stops & overnight gap survival |
| **Era 4: Retail Liquidity Boom** | 2021-01-01 to 2021-12-31 | Sustained secular bull market, broad equity expansion | Tests trend capture & profit-taking barriers |
| **Era 5: Rate Hikes & Inflation** | 2022-01-01 to 2023-03-31 | Global monetary tightening, rangebound consolidation | Tests mean-reversion persistence |
| **Era 6: All-Time Highs & Vol** | 2023-04-01 to 2026-10-15 | Capital expenditure boom, election cycles, regime rotations | Tests contemporary market microstructure |

**Total Trading Sessions:** ~2,667 sessions per continuous symbol (~270,000 total daily bars across 100 stocks).

---

## 4. Corporate Action Adjustment Specifications

The primary flaw identified in the unadjusted Bhavcopy lake (`data/lake/normalized/daily/`) was unadjusted stock splits and bonuses that caused artificial -50% price drops. The following corporate action resolution rules are required:

### 4.1 Stock Splits & Bonus Issues
- **Methodology:** Multiplicative backward price adjustment factor $F_t = \prod_{k \ge t} f_k$.
- **Adjusted Price Formula:**
  $$\text{adj\_price}_t = \text{raw\_price}_t \times F_t$$
- **Adjusted Volume Formula:**
  $$\text{adj\_volume}_t = \frac{\text{raw\_volume}_t}{F_t}$$
- **Verification Rule:** Continuous close-to-close returns across ex-dates must equal genuine market trading returns ($\Delta \text{adj\_close} = \frac{\text{raw\_close}_{\text{ex}} - \text{ex\_price}}{\text{ex\_price}}$).

### 4.2 Demergers & Spinoffs (Resolving Phase 46 Unresolved Items)
1. **Reliance Industries / Jio Financial Services Demerger (2023-07-20):**
   - *Requirement:* Standardize between special pre-open discovery price discovery (Rs 261.85, 9.21% of pre-spinoff parent value) and statutory Section 49(2C) cost apportionment (4.68%).
   - *Authoritative Standard:* Use the official discovered price on ex-date ($F_t = 1.0 - 0.0921 = 0.9079$ applied to historical RIL prices prior to 2023-07-20).
2. **ITC / ITC Hotels Demerger:**
   - *Requirement:* Implement official ex-date price adjustment upon listing based on special discovery session price ratio.

### 4.3 Rights Issues & Partly Paid Shares
1. **Reliance Rights Issue (2020-05-14):**
   - *Requirement:* Implement Theoretical Ex-Rights Price (TERP) ratio adjustment:
     $$\text{TERP Factor} = \frac{N_{\text{old}} \cdot P_{\text{cum}} + N_{\text{new}} \cdot P_{\text{issue}}}{(N_{\text{old}} + N_{\text{new}}) \cdot P_{\text{cum}}}$$
2. **Bharti Airtel Partly-Paid Rights (2019 & 2021):**
   - *Requirement:* Document and isolate partly-paid share trading lines (`BHARTIARTLPP`) from parent equity series.

### 4.4 Cash Dividends & Total Return Index (TRI)
- Provide dual return series:
  1. `PRICE_RETURN`: Split and bonus adjusted; cash dividends unadjusted (matches cash equity delivery accounts).
  2. `TOTAL_RETURN`: Reinvested net cash dividends on ex-date (matches benchmark institutional performance).

---

## 5. Normalized Daily Parquet Schema

Every daily parquet file must adhere strictly to the following schema:

```
Field Name                Type        Description
---------------------------------------------------------------------------------
date                      DATE        Trading date (YYYY-MM-DD)
symbol                    STRING      NSE equity trading symbol (e.g., 'TCS')
isin                      STRING      12-character ISIN identifier (e.g., 'INE467B01029')
open                      DOUBLE      Unadjusted exchange open price (INR)
high                      DOUBLE      Unadjusted exchange high price (INR)
low                       DOUBLE      Unadjusted exchange low price (INR)
close                     DOUBLE      Unadjusted exchange closing price (INR)
volume                    INT64       Executed share volume
turnover                  DOUBLE      Gross trading value (INR)
trades                    INT64       Total executed transaction count
adj_open                  DOUBLE      Backward corporate-action adjusted open
adj_high                  DOUBLE      Backward corporate-action adjusted high
adj_low                   DOUBLE      Backward corporate-action adjusted low
adj_close                 DOUBLE      Backward corporate-action adjusted close
adj_volume                DOUBLE      Backward corporate-action adjusted volume
adjustment_factor         DOUBLE      Cumulative adjustment multiplier (<= 1.0)
corporate_action_flag     BOOLEAN     True if session is an ex-corporate-action date
action_type               STRING      'NONE', 'SPLIT', 'BONUS', 'RIGHTS', 'DEMERGER'
return_series_type        STRING      'PRICE_RETURN' or 'TOTAL_RETURN'
adjustment_version        STRING      Canonical pipeline version (e.g., 'CA_MODEL_V4')
```

---

## 6. Automated Data Quality Invariants

Before ingestion into the swing research engine, datasets must pass automated validation:

1. **Price Boundary Invariants:**
   - $\text{adj\_low} \le \text{adj\_open} \le \text{adj\_high}$
   - $\text{adj\_low} \le \text{adj\_close} \le \text{adj\_high}$
   - $\text{adj\_price} > 0.0$ strictly for all price fields.
2. **Calendar Continuity Invariants:**
   - Zero missing trading days against official NSE holiday calendar.
   - Separate Muhurat trading sessions with dedicated session tags.
3. **No Unadjusted Split Anomalies:**
   - No single-day return $|\Delta \text{adj\_close}| > 25\%$ without an explicit authenticated market news or earnings shock record.

---

## 7. Delivery Summary & Migration Steps

1. **Phase 4.1:** Curate NSE corporate action circulars for all NIFTY 100 stocks (2016–2026).
2. **Phase 4.2:** Implement `scripts/build_adjusted_daily_lake.py` applying `CA_MODEL_V4` to the existing 201 daily Bhavcopy lake partitions.
3. **Phase 4.3:** Emit certified dataset `data/research/derived/adjusted/derived_adjusted_daily_nifty100_v1.parquet`.
4. **Phase 4.4:** Re-run Phase 4 empirical swing tests across the expanded universe.
