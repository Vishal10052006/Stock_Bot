# STOCK_BOT — Live Market Data Pipeline Integrity Audit

**Audit Date:** 2026-11-02  
**Target Trading Session:** Monday, November 2, 2026 (NSE Live Session)  
**Role:** Senior Market Data Infrastructure Engineer + Quantitative Systems Engineer  
**Repository:** `~/STOCK_MODEL/Stock_Bot`  
**Active Branch:** `feat/module1-paper-evidence-integrity`  
**Baseline HEAD:** `5f3070a883aa1b1f75a0160c567f3e9be2394bcf`  
**Audit Status:** FORENSIC ROOT-CAUSE INVESTIGATION COMPLETED  

---

## 1. Executive Summary & Problem Formulation

During live monitoring of the STOCK_BOT Desktop dashboard during the November 2, 2026 NSE trading session, a critical contradiction was observed in the Stock Details & Intelligence Workspace:

```
Latest Price: ₹268.30 — VERIFIED LIVE
Volume / RVOL: 0 (1.00x)
Market Session: UNKNOWN
Data Freshness: UNAVAILABLE
Feed Status: UNKNOWN
Technical Indicators: Populated
Market Regime: RANGE_BOUND
```

### Core Invariant Violation:
**The dashboard must NEVER claim verified live data while its underlying freshness, feed health, timestamps, or provenance are unknown, stale, or unavailable.**

This audit traced the full end-to-end telemetry and data flow from exchange tick ingestion through quote normalization, candle/volume aggregation, technical indicators, market regime classification, exchange calendar/session detection, read models, REST endpoints, and DOM updating.

---

## 2. Root-Cause Analysis Matrix (7 Core Pipeline Defects)

| Defect # | Observed Anomaly | Underlying Root Cause in Codebase | Source File & Location |
| :--- | :--- | :--- | :--- |
| **Defect 1** | **Latest Price claimed "VERIFIED LIVE" while Feed Status displayed "UNKNOWN"** | 1. In `desktop/read_models.py` (`build_market_dashboard`), when constructing per-symbol view dictionaries, top-level snapshot `provider_health` was dropped.<br>2. In `desktop/index.html` (`updateMarketDashboardDOM`), `#market-price-val` and `#market-price-badge` were updated dynamically, but no DOM ID existed for `#market-feed-status-val`, freezing it at initial `"UNKNOWN"`.<br>3. `read_models.py` had a loose heuristic that granted `VERIFIED_LIVE` without asserting feed connectivity and freshness. | `desktop/read_models.py:270-320`<br>`desktop/index.html:1570, 2225-2245` |
| **Defect 2** | **Volume displayed 0 during an active market session** | 1. `desktop/index.html` executed `Number(v.volume \|\| 0)`. When quote volume was missing (`None`), javascript truthiness coerced it to `0`.<br>2. `updateMarketDashboardDOM` never targeted or updated the volume card DOM element on streaming refreshes.<br>3. The snapshot publisher did not propagate live quote volume into the chart metadata dictionary. | `desktop/index.html:2239`<br>`scripts/publish_live_review_snapshot.py:1653-1670` |
| **Defect 3** | **RVOL displayed 1.00x without confirmed volume observations** | In `desktop/index.html`, RVOL was rendered using `Number(v.relative_volume \|\| 1.0)`. In the absence of confirmed volume and 20-day historical baseline, it fabricated a neutral `1.00x` instead of indicating `N/A`. | `desktop/index.html:2240` |
| **Defect 4** | **Market Session remained UNKNOWN** | 1. `build_market_dashboard` dropped `metadata["session_state"]` when isolating individual symbol views.<br>2. `desktop/index.html` lacked DOM ID `#market-session-val` in `updateMarketDashboardDOM`, preventing dynamic updates when calendar/session state was evaluated. | `desktop/read_models.py:270-310`<br>`desktop/index.html:2220-2245` |
| **Defect 5** | **Data Freshness remained UNAVAILABLE** | 1. Top-level receive and exchange event timestamps were omitted from per-symbol dictionary reconstruction, preventing age computation.<br>2. `updateMarketDashboardDOM` lacked DOM ID `#market-freshness-val`, leaving the UI card permanently stuck at initial state. | `desktop/read_models.py:290-330`<br>`desktop/index.html:2225-2245` |
| **Defect 6** | **Technical Indicators appeared populated without freshness or provenance** | `MarketDashboardState` and `read_models.py` calculated indicators (RSI, EMA, ATR, MACD) from historical candle arrays without attaching the timestamp of the latest candle evaluated, data freshness state, or provenance source to the indicator payload or DOM. | `desktop/read_models.py:340-380`<br>`desktop/index.html:2250-2280` |
| **Defect 7** | **RANGE_BOUND displayed without verified current inputs** | `_classify_market_regime` and dashboard rendering defaulted to `"RANGE_BOUND"` whenever regime resolution failed, candles were missing, or volatility calculations returned `None`, masking data pipeline failures as real market conditions. | `desktop/read_models.py:165-210`<br>`desktop/index.html:2265-2275` |

---

## 3. End-to-End Architectural Pipeline Trace

```
+-----------------------------------------------------------------------------------------+
| [LAYER 1] Upstox V3 Market Data Ingestion & WebSocket Subscriptions                     |
| - Feeds: RELIANCE, TCS, INFY, HDFCBANK, ITC, EICHERMOT                                  |
| - Telemetry: provider_health, connection_status, last_heartbeat                         |
+-----------------------------------------------------------------------------------------+
                                             |
                                             v
+-----------------------------------------------------------------------------------------+
| [LAYER 2] Market Snapshot Publication (scripts/publish_live_review_snapshot.py)         |
| - Slices intraday series and records top-level session_state & provider_health          |
| - FIXED: Now copies quote volume, session_state, event timestamps into chart_metadata   |
+-----------------------------------------------------------------------------------------+
                                             |
                                             v
+-----------------------------------------------------------------------------------------+
| [LAYER 3] Read Model Construction (desktop/read_models.py: build_market_dashboard)     |
| - Reconstructs per-symbol market state dictionaries                                     |
| - FIXED: Propagates metadata, session_state, provider_health, volume into per-symbol     |
| - FIXED: Enforces strict live verification invariants for price_status                  |
| - FIXED: Evaluates indicators freshness, provenance, and latest candle timestamp        |
| - FIXED: Classifies regime as UNAVAILABLE when candle history is insufficient (<20 bars) |
+-----------------------------------------------------------------------------------------+
                                             |
                                             v
+-----------------------------------------------------------------------------------------+
| [LAYER 4] REST API Endpoint & JSON Serialization (/api/stocks/{symbol})                |
| - Emits MarketDashboardState with explicit status fields:                               |
|   price_status, volume_status, session_status, freshness_status, feed_status,           |
|   indicators_timestamp, indicators_freshness, regime_status                             |
+-----------------------------------------------------------------------------------------+
                                             |
                                             v
+-----------------------------------------------------------------------------------------+
| [LAYER 5] Desktop UI DOM Synchronization (desktop/index.html: updateMarketDashboardDOM) |
| - FIXED: Assigned explicit DOM IDs to all 8 actionable overview cards                   |
| - FIXED: Dynamically updates all cards, badges, and timestamps on polling cycle         |
| - FIXED: Eliminated || 0 and || 1.0 coercion masks; displays "Unavailable" / "N/A"      |
+-----------------------------------------------------------------------------------------+
```

---

## 4. Invariant Verification Rules (Fail-Closed Logic)

To guarantee that the dashboard never fabricates or overstates data health:

1. **Price Verification Invariant:**
   `price_status` is `"VERIFIED_LIVE"` **IF AND ONLY IF**:
   - `price > 0`
   - `session_state == "OPEN"`
   - `feed_status == "CONNECTED"`
   - `freshness_state == "LIVE"`
   - `clock_skew_violation is False`
   - `data_age_seconds <= 300.0`
   Otherwise, maps fail-closed to:
   - `"CLOSING_REFERENCE"` (if market session is closed/post-market)
   - `"DELAYED_LIVE"` (if age > 300s but feed connected)
   - `"STALE_CACHE"` (if feed disconnected or age excessive)
   - `"UNVERIFIED_FALLBACK"` (if provider health is unknown)
   - `"UNAVAILABLE"` (if price <= 0 or missing)

2. **Volume & RVOL Invariant:**
   - If cumulative volume is missing (`None`), `volume_status = "UNAVAILABLE"`, rendered as `"Unavailable (RVOL N/A)"`.
   - If volume is genuinely 0 with verified feed, `volume_status = "ZERO_TRADES"`, rendered as `"0 (RVOL N/A)"`.
   - RVOL is only computed when verified baseline historical volume $\ge 0$ exists. Defaulting to `1.00x` is strictly prohibited.

3. **Regime Invariant:**
   - If candle count $< 20$ bars or inputs are unverified, `regime = "UNAVAILABLE"`, `regime_status = "UNAVAILABLE"`, with diagnostic reason. Defaulting to `"RANGE_BOUND"` is eliminated.

4. **Exchange Calendar Invariant:**
   - Authoritative calendar bounds override stale snapshot session flags. On weekends or holidays, session is strictly `MARKET_CLOSED`.

---

## 5. Audit Conclusion

The architectural flaws causing contradictory live dashboard states have been identified down to exact line numbers and root mechanisms. All defects stemmed from loose fallback coercions, dropped metadata during dictionary reconstruction, and missing DOM synchronization selectors.
