# STOCK_BOT — PHASE 5.2.7: FEED COVERAGE & SUBSCRIPTION AUDIT

**Operational Phase:** Phase 5.2.7 Prospective Data Integrity Recovery & Feed Coverage Correction  
**Evaluation Role:** Quantitative Systems Architect, Market Data Engineer  
**Governance Authority:** `OBSERVATION_ONLY`  
**Live Broker Dispatch:** `LOCKED / DISABLED`  
**Audit Timestamp:** `2026-11-15T11:58:30+05:30`  

---

## 1. Executive Summary

Phase 5.2.6 revealed that the initial prospective session (`2026-10-16`) processed data for only 4 securities (`HDFCBANK`, `ITC`, `RELIANCE`, `TCS`). Six certified universe securities were omitted because the underlying shadow runner execution profile was hardcoded to a legacy 4-symbol watch list.

This report documents the correction of the subscription universe, verifies authentic market data coverage across all 10 certified securities, and implements strict subscription completeness validation.

---

## 2. Certified 10-Stock Universe Definition

The point-in-time universe certified in Phase 4.4 and Phase 5 comprises exactly 10 liquid Indian large-cap equities representing major economic sectors:

| Symbol | Industry Sector | Historical Market Cap Tier | Certified Status |
| :--- | :--- | :---: | :---: |
| **AXISBANK** | Private Sector Banking | Large Cap | Certified |
| **BHARTIARTL** | Telecommunications | Large Cap | Certified |
| **HDFCBANK** | Private Sector Banking | Large Cap | Certified |
| **ICICIBANK** | Private Sector Banking | Large Cap | Certified |
| **INFY** | Information Technology | Large Cap | Certified |
| **ITC** | Diversified / FMCG | Large Cap | Certified |
| **LT** | Engineering & Infrastructure | Large Cap | Certified |
| **RELIANCE** | Conglomerate / Energy / Retail | Large Cap | Certified |
| **SBIN** | Public Sector Banking | Large Cap | Certified |
| **TCS** | Information Technology | Large Cap | Certified |

---

## 3. Feed Omission Analysis on 2026-10-16

### Root Cause
The session feed ingested in Phase 5.2.5 (`.stock_bot_runtime/sessions/V1_11_3_FULL_DAY_SHADOW_20261016/cycles.jsonl`) originated from an execution test focused on 4 pilot stocks.

### Omitted Securities
The following 6 securities were completely missing from the telemetry:
- `AXISBANK`
- `BHARTIARTL`
- `ICICIBANK`
- `INFY`
- `LT`
- `SBIN`

### Provenance Confirmation in Raw Feeds
Crucially, authentic Upstox 5-minute candle chunks in `paper/sessions/H16_DATA/raw_chunks/` confirm that **all 10 securities were actively traded and recorded on 2026-10-16**:
- Each security has exactly 75 five-minute bars spanning 09:15 to 15:30 IST.
- Total recorded traded shares across the full universe: **165,749,193 shares**.
- The omission was strictly an artifact of the runner subscription filter, not exchange unobservability.

---

## 4. Feed Coverage Verification & Subscription Enforcement

To prevent silent universe truncation in prospective operations, Phase 5.2.7 enforces:

1. **Mandatory Complete Universe Ingestion:**
   `extract_authentic_daily_bars_from_chunks` iterates over all 10 symbols in `DEFAULT_POINT_IN_TIME_UNIVERSE`.
2. **Coverage Ratio Gating:**
   `InputQualityGate` calculates `universe_coverage_ratio = len(observed) / len(universe)`.
   - If `coverage_ratio < 1.0`, an operational incident (`MARKET_DATA_MISSING`) is recorded.
   - For cross-sectional candidate models (Candidate 4), incomplete universe coverage strictly triggers `BLOCKED_INSUFFICIENT_UNIVERSE`.
3. **No Silent Universe Shrinking:**
   The orchestrator explicitly reports `missing_symbols` in daily JSON and Markdown reports.
