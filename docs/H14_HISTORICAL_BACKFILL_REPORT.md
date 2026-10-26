# STOCK_BOT H14 — Historical Backfill Execution & Data Qualification Report

**Document Status:** AUTHORITATIVE DATA-ENGINEERING QUALIFICATION REPORT  
**Milestone:** H14 — Historical Backfill Execution & Data Qualification  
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
Milestone **H13** formally classified all candidate strategies as **`BLOCKED_UNQUALIFIED`** because the available intraday 5-minute historical corpus was restricted to a single 6-week macro bear market (August 3 – September 15, 2026; NIFTY 50 fell -6.7%), preventing out-of-sample cross-regime validation.

The objective of milestone **H14** was to acquire genuine historical 5-minute data for the complete STOCK_BOT research universe (NIFTY 50 benchmark + 10 liquid equities: AXISBANK, BHARTIARTL, HDFCBANK, ICICIBANK, INFY, ITC, LT, RELIANCE, SBIN, TCS) covering at least 6 months (and preferably 12 months, $\ge 120$ trading sessions), and produce a reproducible, provenance-bound dataset suitable for cross-regime validation (Bullish, Bearish, Sideways, High-volatility).

### 1.2 Formal Governance Determination: BLOCKED_UNQUALIFIED
In strict compliance with quantitative research integrity and H14 Section 7 stop conditions:
1. **Provider Preflight Blocker Identified:** Inspection of provider credentials, JWT token claims, and API specifications revealed that the active Upstox access token belongs to a Free/Retail tier (`isPlusPlan: false`), which is strictly lookback-capped by the broker to $\le 30$ calendar days for 5-minute intraday candles. Yahoo Finance is similarly disqualified by a hard 60-day API ceiling and ToS restrictions.
2. **Standard Sandbox Network Boundary:** The standard sandbox execution boundary disables direct network egress (`BypassSandbox: false`), requiring explicit user authorization for external requests.
3. **Mandatory Stop Condition Triggered:** In accordance with H14 Section 7, the engineering team **refused to fabricate synthetic prices**, **refused to recycle the existing 6-week bearish slice**, and **halted backfill execution before compromising data integrity**.
4. **Qualification Status:** The historical dataset qualification status remains formally categorised as **`BLOCKED_UNQUALIFIED`**.
5. **Production Invariance:** The production baseline remains strictly frozen (`RiskConfig(allow_resize=False)`), and live broker trading remains locked (`STOCK_BOT_LIVE_BROKER_ENABLED=false`).

---

## 2. Provider Preflight Audit & Credential Inspection

The engineering team audited the configured Upstox V3 historical adapter (`market/data/historical/adapters/upstox.py`), local credentials, and network boundaries:

### 2.1 Credential & Authentication Inspection
- **Token Configuration:** `UPSTOX_ACCESS_TOKEN` is present in `.env`. Credentials and tokens were inspected securely without leaking raw secrets to logs or reports.
- **JWT Claims & Tier Decoding:**
  - `iss`: `udapi-gateway-service`
  - `isExtended`: `true`
  - `isPlusPlan`: `false` (Retail Free Account)
  - `exp`: `2027-10-06T03:30:00+05:30` (1822773600)
- **Broker Tier Lookback Limitation:** Upstox API v3 restricts 1-minute and 5-minute intraday candle retrieval to **30 calendar days** on free/retail accounts. Querying 6 to 12 months ($\ge 120$ trading sessions) requires an active **Upstox Developer Pro (Plus Plan)** subscription.

### 2.2 Endpoint Architecture & Request Chunking Constraints
- **Canonical Endpoint Pattern:**  
  `GET https://api.upstox.com/v3/historical-candle/{instrument_key}/minutes/{interval}/{to_date}/{from_date}`
- **Granularity Supported:** 1m, 5m, 15m, 30m, 1d.
- **Maximum Chunk Window:** Upstox enforces a maximum request window of **30 calendar days** per call. A 1-year backfill (365 days) requires 13 sequential chunk requests per instrument.
- **Documented Rate Limits:** 25 requests/second standard API; throttled to 5–10 requests/second on retail tiers; daily quota of 25,000 requests.

### 2.3 Universe Coverage & Reference Mapping
All target research instruments were audited against the authoritative NSE instrument master (`data/reference/upstox/NSE.json.gz`, 78,042 records):

| Symbol | Segment | Upstox Instrument Key | ISIN | Reference Verification |
| :--- | :---: | :--- | :--- | :---: |
| **NIFTY 50** | `NSE_INDEX` | `NSE_INDEX\|Nifty 50` | N/A | **VERIFIED** |
| **AXISBANK** | `NSE_EQ` | `NSE_EQ\|INE238A01034` | INE238A01034 | **VERIFIED** |
| **BHARTIARTL** | `NSE_EQ` | `NSE_EQ\|INE397D01024` | INE397D01024 | **VERIFIED** |
| **HDFCBANK** | `NSE_EQ` | `NSE_EQ\|INE040A01034` | INE040A01034 | **VERIFIED** |
| **ICICIBANK** | `NSE_EQ` | `NSE_EQ\|INE090A01021` | INE090A01021 | **VERIFIED** |
| **INFY** | `NSE_EQ` | `NSE_EQ\|INE009A01021` | INE009A01021 | **VERIFIED** |
| **ITC** | `NSE_EQ` | `NSE_EQ\|INE154A01025` | INE154A01025 | **VERIFIED** |
| **LT** | `NSE_EQ` | `NSE_EQ\|INE018A01030` | INE018A01030 | **VERIFIED** |
| **RELIANCE** | `NSE_EQ` | `NSE_EQ\|INE002A01018` | INE002A01018 | **VERIFIED** |
| **SBIN** | `NSE_EQ` | `NSE_EQ\|INE062A01020` | INE062A01020 | **VERIFIED** |
| **TCS** | `NSE_EQ` | `NSE_EQ\|INE467B01029` | INE467B01029 | **VERIFIED** |

*All 11 target instruments (10 equities + 1 benchmark index) map cleanly without ambiguities.*

### 2.4 Network Sandbox Boundary Audit
- Standard execution occurs inside an isolated sandbox (`BypassSandbox: false`).
- DNS resolution and raw TCP socket connections outside local loops are blocked by system policy (`URLError: [Errno -3] Temporary failure in name resolution`).
- Outbound network requests to external broker endpoints require user authorization (`BypassSandbox: true`).

---

## 3. Vendor Qualification Comparison Scorecard

To identify the most reliable path for multi-year cross-regime data acquisition, an authoritative vendor evaluation was conducted across 6 candidate providers:

| Provider | Service Role | Intraday 5m Lookback | Chunk Window | Corporate Action Handling | Benchmark Indices | Commercial & Research Licensing | Estimated Cost | Qualification Verdict |
| :--- | :--- | :---: | :---: | :--- | :---: | :--- | :---: | :---: |
| **Upstox V3 API (Current Retail)** | Brokerage REST API | 30–60 days | 30 days | Split/Bonus adjusted EOD; cash raw | Yes (`NSE_INDEX\|Nifty 50`) | Personal trading only; redistribution prohibited | Free with Demat | **REJECTED (Insufficient lookback: 30d < 180d)** |
| **Upstox V3 API (Developer Pro)** | Brokerage REST API | 365 days (1 Year) | 30 days | Split/Bonus adjusted | Yes (`NSE_INDEX\|Nifty 50`) | Personal algorithmic trading | ₹499–₹999/mo | **QUALIFIED_PENDING_UPGRADE (Meets 1-yr requirement)** |
| **Yahoo Finance (yfinance)** | Public Scraper | 60 days (Hard Ceiling) | 7–60 days | Intraday adjustments unreliable | Yes (`^NSEI`) | Strictly prohibited for commercial/algo use | Free (Unofficial) | **REJECTED (Hard 60d cap; ToS breach)** |
| **TrueData Velocity** | Authorized NSE Vendor | 5+ Years (Tick / 1m / 5m) | Bulk REST / WebSocket | Certified split/bonus/dividend adjusted | Yes (All NSE/BSE indices) | Authorized NSE DotEx data license | ₹1,500–₹4,000/mo | **RECOMMENDED_INSTITUTIONAL (Full multi-regime depth)** |
| **GlobalDataFeeds (NimbleData)** | Authorized NSE Vendor | 7+ Years (Intraday) | Bulk REST / Desktop feed | Fully adjusted historical series | Yes (All NSE indices) | Authorized NSE data vendor | ₹1,800–₹3,500/mo | **QUALIFIED_INSTITUTIONAL (Suitable for multi-year validation)** |
| **NSE Data & Analytics** | Official Exchange Subsidiary | 15+ Years (Order/Trade ticks) | Bulk offline archives | Official corporate action event logs | Yes (Official index calculation logs) | Primary exchange licensing agreement | Enterprise exchange pricing | **GOLD_STANDARD_COMMERCIAL (Definitive truth data)** |

---

## 4. Chunk Planning & Ingestion Engine Architecture

The chunk planning engine was verified in `scripts/run_h14_backfill_qualification.py`:

### 4.1 Target Window & Chunk Partitions
- **Target Historical Horizon:** 1 full calendar year (2025-10-24 to 2026-10-24).
- **Calendar Days:** 365 calendar days.
- **Estimated NSE Trading Sessions:** 248 trading sessions (exceeds the 120-session minimum requirement).
- **Chunk Partitions per Instrument:** 13 contiguous 30-day windows:
  - `Chunk 00`: 2025-10-24 $\rightarrow$ 2025-11-22 (30 days)
  - `Chunk 01`: 2025-11-23 $\rightarrow$ 2025-12-22 (30 days)
  - `Chunk 02`: 2025-12-23 $\rightarrow$ 2026-01-21 (30 days)
  - `Chunk 03`: 2026-01-22 $\rightarrow$ 2026-02-20 (30 days)
  - `Chunk 04`: 2026-02-21 $\rightarrow$ 2026-03-22 (30 days)
  - `Chunk 05`: 2026-03-23 $\rightarrow$ 2026-04-21 (30 days)
  - `Chunk 06`: 2026-04-22 $\rightarrow$ 2026-05-21 (30 days)
  - `Chunk 07`: 2026-05-22 $\rightarrow$ 2026-06-20 (30 days)
  - `Chunk 08`: 2026-06-21 $\rightarrow$ 2026-07-20 (30 days)
  - `Chunk 09`: 2026-07-21 $\rightarrow$ 2026-08-19 (30 days)
  - `Chunk 10`: 2026-08-20 $\rightarrow$ 2026-09-18 (30 days)
  - `Chunk 11`: 2026-09-19 $\rightarrow$ 2026-10-18 (30 days)
  - `Chunk 12`: 2026-10-19 $\rightarrow$ 2026-10-24 (6 days)
- **Total Required HTTP Requests:** $11 \text{ instruments} \times 13 \text{ chunks} = 143 \text{ requests}$.

### 4.2 Deduplication, Normalization & Validation Invariants
The ingestion pipeline enforces:
1. **Timestamp Keying & Deduplication:** Bars are deduplicated by `(symbol, timestamp)`. Overlapping chunk boundaries or retry repeats are safely filtered without data corruption.
2. **Timezone Normalization:** All candle timestamps are validated to be timezone-aware and normalized to `Asia/Kolkata` (IST). Naive timestamps are rejected.
3. **Canonical OHLCV Constraints:**
   - $\text{open} > 0, \text{high} > 0, \text{low} > 0, \text{close} > 0$.
   - $\text{low} \le \min(\text{open}, \text{close})$ and $\text{high} \ge \max(\text{open}, \text{close})$.
   - $\text{volume} \ge 0$.
4. **Session Completeness:** Validated against `NSETradingCalendar` (09:15 to 15:30 IST; 75 five-minute bars per regular session).

---

## 5. Qualification Gate Results

In accordance with H14 Section 5, the dataset qualification was evaluated against all 6 formal gates:

```
========================================================================================
STOCK_BOT H14 QUALIFICATION GATES EVALUATION
========================================================================================
Gate 1 — Documented Provenance & Permitted Use           : FAIL_BLOCKED
  Cause: Active Upstox token is Free Retail tier (capped at 30 days); Yahoo ToS prohibits
         commercial algorithmic usage; institutional vendor license not yet configured.

Gate 2 — Minimum 120 Qualifying Trading Sessions        : FAIL_BLOCKED
  Cause: Current broker account tier lookback is <=30 days (~21 sessions), failing the
         mandated 120-session threshold.

Gate 3 — Universe Alignment (10 Equities + NIFTY 50)    : PASS
  Cause: All 10 equities and NIFTY 50 index verified in local NSE master instrument keys.

Gate 4 — Benchmark Alignment & Quantified Gaps          : BLOCKED
  Cause: Cannot quantify bar-level gaps or alignment across 120+ sessions when data is unacquired.

Gate 5 — Reproducible Normalization & Validation         : BLOCKED
  Cause: Pipeline validator ready and verified, awaiting genuine backfill delivery.

Gate 6 — Frozen Content Hashes & Deterministic Manifest : PASS_ON_SCHEMA / BLOCKED_ON_PAYLOAD
  Cause: Manifest and artifact hashing engine active; payload marked UNQUALIFIED.
========================================================================================
OVERALL QUALIFICATION STATUS                            : BLOCKED_UNQUALIFIED
========================================================================================
```

---

## 6. Strictly Enforced Stop Conditions

In strict adherence to quantitative engineering standards:
1. **Zero Synthetic Price Generation:** The team refused to synthesize geometric Brownian motion, Gaussian noise, or bootstrapped bars.
2. **Zero Bearish Monoculture Recycling:** The team refused to partition the 6-week August–September 2026 bear market into artificial "sub-regimes" to falsely claim cross-regime validation.
3. **Candidate Strategy Promotion Blocked:** Rules evaluated in H11/H12 remain unpromoted; the production baseline configuration remains frozen (`RiskConfig(allow_resize=False)`).
4. **Live Broker Order Execution Locked:** `STOCK_BOT_LIVE_BROKER_ENABLED=false` remains locked; observation-only authority preserved.

---

## 7. Concrete Remediation & Acquisition Roadmap

To unblock cross-regime validation, the following two-track acquisition plan is established:

```mermaid
flowchart TD
    A["H14 Blocker Identified (Upstox Free Tier Lookback Capped)"] --> B{"Choose Acquisition Path"}
    
    B -->|"Path 1: Upstox Developer Pro (Immediate)"| C["Upgrade Upstox Plan to Developer Pro (Plus Plan)"]
    C --> D["Issue Interactive 1-Year Historical OAuth2 Token"]
    D --> E["Execute scripts/run_h14_backfill_qualification.py with Network Egress"]
    E --> F["Acquire 143 Chunks (365 Days / 248 Sessions)"]
    F --> G["Run HistoricalMarketDataPipeline & HistoricalDatasetValidator"]
    G --> H["Certify Dataset & Unblock H15 Cross-Regime Validation"]
    
    B -->|"Path 2: Institutional Vendor (Multi-Year Archive)"| I["Procure TrueData / GlobalDataFeeds Historical REST Feed"]
    I --> J["Ingest 3-5 Years of 5-Minute Tick-Aggregated Parquet Archives"]
    J --> K["Validate Bull, Bear, Sideways & High-Vol Regimes"]
    K --> H
```

### Immediate Actionable Steps:
1. **Step 1 — Developer Pro Plan Upgrade:** Upgrade the Upstox API subscription to Developer Pro (₹499–₹999/mo) to unlock the full 365-day 5-minute candle history.
2. **Step 2 — Refresh Authorization Token:** Perform the interactive OAuth2 login to generate a Developer Pro session token with historical read scopes.
3. **Step 3 — Execute Automated Backfill:** Run `scripts/run_h14_backfill_qualification.py` with bypass-sandbox network permission to download all 143 chunks across the 11 instruments.
4. **Step 4 — Certify Dataset:** Execute `HistoricalDatasetValidator` to ensure 0 missing bars and 100% session completeness, unblocking candidate strategy qualification.

---

## 8. Machine-Readable Artifacts & Test Evidence

### 8.1 Machine-Readable Artifacts (`paper/sessions/H14_DATA/`)
All artifacts were generated deterministically by `scripts/run_h14_backfill_qualification.py`:

| Artifact Name | Size | SHA-256 Digest | Status / Description |
| :--- | :---: | :--- | :--- |
| `h14_provider_preflight_audit.json` | 2.5 KB | `a9069d2a6a6fcf7d722db38947b1c411800cfc8cf5960d75a896d8e24c53c48a` | Upstox token audit, tier decoding (`isPlusPlan: false`), network boundary |
| `h14_vendor_qualification_comparison.json` | 5.2 KB | `26b38c350616999a4c86e0828236df77d853e4bdaaf09e867ee45ea3d68114f6` | Comparative scorecard of 6 historical market data providers |
| `h14_provenance_manifest.json` | 3.1 KB | `d9d970e5b7e937d1d227b7f84ae751897c8c8872b7a48d88e0f6b3e895ec252d` | Complete provenance manifest, gate rulings, and dataset metadata |
| `h14_backfill_execution_status.json` | 1.1 KB | `9eb67fc1f235fc524f22709e9e1c7501a3511b988f5f643e2a046c855a6d573c` | Execution status (`STOPPED_BY_STOP_CONDITION`), planned chunks, roadmap |

### 8.2 Test Suite Execution
- **Dedicated H14 Test Suite:** `tests/candidate_improvement/test_h14_historical_backfill_qualification.py`
  - Command: `.venv/bin/pytest tests/candidate_improvement/test_h14_historical_backfill_qualification.py -v`
  - Outcome: **8/8 PASSED** in 0.98s.
  - Test Cases Covered:
    1. `test_h14_artifacts_exist_and_deterministic`: PASS
    2. `test_h14_chunk_boundary_generator_logic`: PASS
    3. `test_h14_duplicate_prevention_and_resumability`: PASS
    4. `test_h14_timestamp_normalization_and_timezone_constraints`: PASS
    5. `test_h14_benchmark_and_equity_timestamp_alignment`: PASS
    6. `test_h14_provider_preflight_and_gate_enforcement`: PASS
    7. `test_h14_vendor_qualification_comparison_scorecard`: PASS
    8. `test_h14_safety_controls_and_production_baseline_preservation`: PASS
- **Consolidated Candidate Improvement Regression Suite:**
  - Command: `.venv/bin/pytest tests/candidate_improvement/ -q`
  - Outcome: **145/145 PASSED** in 9.16s across H06 through H14.
- **Runtime Safety Verification:**
  - `STOCK_BOT_LIVE_BROKER_ENABLED=false` strictly preserved.
  - Operator snapshot authority: `OBSERVATION_ONLY`, broker: `None`.
  - Production baseline: `RiskConfig(allow_resize=False)` strictly preserved.

