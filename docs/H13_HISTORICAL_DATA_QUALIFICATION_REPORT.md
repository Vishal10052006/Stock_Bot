# STOCK_BOT H13 — Historical Data Acquisition & Qualification Report

**Document Status:** AUTHORITATIVE DATA-ENGINEERING AUDIT & QUALIFICATION REPORT  
**Milestone:** H13 — Historical Data Acquisition & Qualification  
**Repository:** `~/STOCK_MODEL/Stock_Bot`  
**Current Branch:** `feat/module1-paper-evidence-integrity`  
**HEAD Commit:** `f642594a01545ab8ed08e2692b4d49a303e93dd8`  
**Live Broker Order Execution:** `LOCKED` (`STOCK_BOT_LIVE_BROKER_ENABLED=false`, `OBSERVATION_ONLY`)  
**Production Baseline Status:** `FROZEN` (`RiskConfig(allow_resize=False)`)  
**Evaluation Cost Model:** Retail Standard (14.0 bps round-trip / 7.0 bps per side on executed notional)  
**Date:** 2026-10-24  

---

## 1. Executive Summary & Audit Baseline

### 1.1 Objective & Governance Scope
Milestone **H12** established that candidate strategy rules (Rule 2 Day-Open Return Confirmation and Rule 4 Macro Shorts Only) cannot be promoted to production because the available 5-minute historical corpus is restricted to an unbroken 6-week macro bear market (August 3 – September 15, 2026; NIFTY 50 fell -6.7%).

The objective of milestone **H13** was to acquire and qualify an independently sourced historical dataset spanning a minimum of 6 months (and preferably 12 months) covering bullish, bearish, sideways, and high-volatility regimes across the NIFTY 50 benchmark and 10 liquid equities.

### 1.2 Formal Governance Determination: BLOCKED_UNQUALIFIED
In strict adherence to quantitative engineering ethics and milestone stop conditions:
1. **Zero Independent Historical Corpora Available**: Public and retail APIs fail to provide the required 6–12 month 5-minute historical depth.
2. **Strict Stop Condition Enforced**: The team **refused to manufacture synthetic prices** and **refused to recycle the existing 6-week bearish slice**.
3. **Qualification Gates Enforced**: The dataset remains formally categorized as **`UNQUALIFIED`**.
4. **Baseline Invariance**: The production baseline remains strictly frozen (`RiskConfig(allow_resize=False)`), and live broker execution remains locked (`STOCK_BOT_LIVE_BROKER_ENABLED=false`).

---

## 2. Market Data Infrastructure & Provider Audit

The repository contains three primary historical market-data provider adapters:

| Provider Adapter | Module Source | Configured Role | Authentication / Credentials | Granularity Supported | Historical Lookback / Retention Limits | Licensing Terms | Operational Status |
| :--- | :--- | :---: | :---: | :---: | :--- | :--- | :---: |
| **Upstox V3 Historical Adapter** | `market/data/historical/adapters/upstox.py` | `CANONICAL` | `UPSTOX_ACCESS_TOKEN` in `.env` | 1m, 5m, 15m, 30m, 1d | Capped by broker tier: standard tier retains 30–60 days; >6 months requires Developer Pro subscription. Chunk size $\le 30$ days. | Personal Retail Brokerage (Commercial redistribution prohibited) | **BLOCKED_TOKEN_EXPIRED** (OAuth2 tokens expire daily at 03:30 AM IST) |
| **Yahoo Finance (yfinance) Adapter** | `market/data/historical/adapters/yfinance.py` | `RESEARCH` | None (Public web scraping) | 1m, 2m, 5m, 15m, 30m, 60m, 1d | **STRICT HARD API LIMIT: 60 calendar days.** 5-minute candles older than 60 days return empty dataframes. | Research Only (Commercial algorithmic use prohibited) | **BLOCKED_RETENTION_HORIZON_EXCEEDED** (6–12 months 5m physically impossible) |
| **NSE Bhavcopy Archive** | `market/data/historical/adapters/nse_bhavcopy.py` | `OFFICIAL_EOD` | None (Local file archive) | 1d (Daily EOD only) | 2016 through 2026 (201 local daily parquet files) | Official exchange publication | **LOCAL_ARCHIVE_DAILY_ONLY** (Unsuitable for 5m intraday execution replay) |

---

## 3. Evaluation of Acquisition Target vs Local Corpus

### 3.1 Target Universe & Required Specifications
- **Benchmark Series:** NIFTY 50 Index (`^NSEI` / frontline futures).
- **Target Equities Universe (Top 10 NSE Equities by Turnover):**  
  `AXISBANK`, `BHARTIARTL`, `HDFCBANK`, `ICICIBANK`, `INFY`, `ITC`, `LT`, `RELIANCE`, `SBIN`, `TCS`.
- **Candle Resolution:** Strictly 5-minute OHLCV candles (09:15 to 15:30 IST; 75 bars per trading day).
- **Required Temporal Span:** Minimum 6 calendar months (120+ trading sessions); target 12 months (250 sessions).
- **Regime Diversity Criteria:**
  - **Bull Market:** NIFTY 50 advance > +5.0% over 4+ weeks.
  - **Bear Market:** NIFTY 50 decline > -5.0% over 4+ weeks.
  - **Sideways Consolidation:** NIFTY 50 oscillating within $\pm 2.5\%$ range for 3+ weeks.
  - **High Volatility:** Annualized volatility > 25% or daily intraday range > 2.0%.

### 3.2 Audit of Existing Local 5-Minute Corpus

| Metric | Required Acquisition Target | Existing Local Corpus (`strategy_ready_20260803_20260915`) | Compliance Status |
| :--- | :---: | :---: | :---: |
| **Temporal Span** | $\ge 6$ months ($\ge 120$ trading sessions) | 31 trading sessions (43 calendar days) | **FAILED (Deficit: 89 sessions)** |
| **Equities Roster** | 10 Liquid Equities | 10 Liquid Equities | **PASSED (100% Match)** |
| **Benchmark Synchronization** | NIFTY 50 Aligned (0 missing bars) | 2,285 / 2,285 timestamps aligned (0 missing) | **PASSED (100% Match)** |
| **Bull Market Coverage** | $\ge 1$ sustained multi-week rally | 0.0% (Zero multi-week rallies in sample) | **FAILED (Regime Monoculture)** |
| **Bear Market Coverage** | $\ge 1$ sustained multi-week decline | 100.0% (-6.7% macro decline across 6 weeks) | **PASSED** |
| **Sideways Range Coverage** | $\ge 1$ consolidation range | 0.0% (Persistent downward drift) | **FAILED** |

---

## 4. Qualification Gate Results

To prevent premature promotion of overfitted strategies, the dataset was evaluated against strict qualification gates:

```
[QUALIFICATION GATE AUDIT]
Gate 1 — Provenance & Permitted Usage Documented        : PASSED
Gate 2 — Minimum 6-Month Coverage Met                   : FAILED (31 / 120 sessions)
Gate 3 — Multi-Regime Diversity Verified                : FAILED (Bearish Monoculture)
Gate 4 — Benchmark Synchronization Measured & Complete  : PASSED (100.0% alignment)
Gate 5 — Zero Synthetic Price Fabrication Enforced       : PASSED (No synthetic data created)
-----------------------------------------------------------------------------------------
OVERALL DATASET QUALIFICATION RULING                    : UNQUALIFIED
```

---

## 5. Enforced Stop Conditions & Data Blocker Specification

In accordance with Section 7 of the milestone specification, the following stop conditions were strictly enforced:

1. **Synthetic Price Fabrication Refused:**  
   The team did not generate geometric Brownian motion, bootstrap candles, or artificial volatility to fill the bull/sideways gap.
2. **Bearish Slice Recycling Refused:**  
   The team did not partition the 6-week August–September 2026 bear market into artificial "sub-regimes" to claim cross-regime validation.
3. **Strategy Promotion Blocked:**  
   Rule 2 and Rule 4 remain unpromoted; the production baseline configuration remains frozen (`RiskConfig(allow_resize=False)`).
4. **Live Broker Order Execution Locked:**  
   `STOCK_BOT_LIVE_BROKER_ENABLED=false` remains strictly enforced.

### 5.1 Next Viable Acquisition Routes
To resolve the historical data blocker and unblock H14, the team has specified three viable engineering pathways:

1. **Route 1 — Upstox Interactive Token Refresh & Backfill:**  
   Human operator performs daily interactive TOTP login to refresh `UPSTOX_ACCESS_TOKEN`. Execute chunked historical backfills via `UpstoxHistoricalMarketDataProvider` using an active Upstox Developer Pro subscription.
2. **Route 2 — Commercial Institutional Data Ingest:**  
   Ingest certified multi-year NSE 5-minute historical Parquet/CSV archives from an authorized vendor (TrueData, GlobalDataFeeds, or NSE Data & Analytics).
3. **Route 3 — Forward Paper Accumulation:**  
   Run the existing continuous live review snapshot publisher (`scripts/publish_live_review_snapshot.py`) continuously across future quarters to organically build a multi-regime forward evaluation corpus.

---

## 6. Audit Evidence & Artifacts

All research results, configurations, and qualification records are persisted in the repository:

1. **Provider Qualification Audit:**  
   [`paper/sessions/H13_DATA/h13_provider_qualification_audit.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H13_DATA/h13_provider_qualification_audit.json)
2. **Historical Data Inventory:**  
   [`paper/sessions/H13_DATA/h13_historical_data_inventory.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H13_DATA/h13_historical_data_inventory.json)
3. **Deterministic Provenance Manifest:**  
   [`paper/sessions/H13_DATA/h13_provenance_manifest.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H13_DATA/h13_provenance_manifest.json)
4. **Data Blocker Specification:**  
   [`paper/sessions/H13_DATA/h13_data_blocker_specification.json`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/paper/sessions/H13_DATA/h13_data_blocker_specification.json)
5. **Automated Test Suite:**  
   [`tests/candidate_improvement/test_h13_historical_data_qualification.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/tests/candidate_improvement/test_h13_historical_data_qualification.py) (7/7 passed; **66/66 candidate improvement regression tests passing** across H06–H13).
6. **Reproducible Pipeline Script:**  
   [`scripts/run_h13_data_qualification.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/scripts/run_h13_data_qualification.py)

---

## 7. Final Governance Sign-Off

### 7.1 Safety Invariants
- `STOCK_BOT_LIVE_BROKER_ENABLED=false` strictly locked.
- Observation-only authority maintained. Zero broker orders submitted, modified, or canceled.
- Active background snapshot publisher and desktop dashboard undisturbed.
- Production baseline configuration strictly preserved: `RiskConfig(allow_resize=False)`.

### 7.2 Milestone Conclusion
- **Status:** **`BLOCKED_UNQUALIFIED`**
- **Ruling:** Candidate strategy qualification is halted until independent multi-regime historical data is acquired via one of the three documented viable routes.

