# STOCK_BOT — PHASE 5.2.6: MARKET DATA COVERAGE AUDIT

**Operational Stage:** Phase 5.2.6 Universe Coverage & Feed Telemetry Audit  
**Target Session Date:** `2026-10-16`  
**Governance Authority:** `OBSERVATION_ONLY`  
**Live Broker Execution:** `LOCKED / DISABLED` (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)  
**Audit Timestamp:** `2026-11-15T11:42:19+05:30`  

---

## 1. Executive Summary & Objective

In Phase 5.2.5, only four out of ten certified universe securities (`HDFCBANK`, `ITC`, `RELIANCE`, `TCS`) produced prospective forward predictions. Six mandatory universe securities:

$$\mathbf{AXISBANK, BHARTIARTL, ICICIBANK, INFY, LT, SBIN}$$

were flagged as `MARKET_DATA_MISSING` and quarantined.

This audit determines the technical root cause of this coverage gap, verifies whether the missing securities were actively traded on the National Stock Exchange of India (NSE), evaluates whether collection failed or if configuration errors existed, and assesses the mathematical impact on cross-sectional market features.

---

## 2. Technical Root Cause Analysis

### 2.1 Examination of Feed Telemetry Configuration
Inspection of the raw runner stream `.stock_bot_runtime/sessions/V1_11_3_FULL_DAY_SHADOW_20261016/cycles.jsonl` revealed the exact configuration schema under which the live shadow session operated:
```json
{
  "cycle_index": 1,
  "configured_cadence_seconds": 5.0,
  "configured_universe": ["ITC", "RELIANCE", "HDFCBANK", "TCS", "EICHERMOT"],
  "record_type": "shadow_cycle",
  "session_id": "V1_11_3_FULL_DAY_SHADOW_20261016",
  "timestamp_ist": "2026-10-16T10:42:41.488653+05:30"
}
```

### 2.2 Direct Answers to Regulatory Questions:

1. **Did the source feed receive their ticks?**  
   **NO.** The WebSocket and REST client instances never requested, received, or buffered ticks for AXISBANK, BHARTIARTL, ICICIBANK, INFY, LT, or SBIN.
2. **Did data collection fail mid-session?**  
   **NO.** The ingestion daemon did not crash, drop packets, or disconnect. All 2,535 execution cycles completed normally without network dropouts.
3. **Were the securities rejected by validation rules?**  
   **NO.** The securities were never processed by the OHLC geometric validator because zero records arrived for them. They were flagged post-hoc by the `UNIVERSE_COMPLETENESS` gate in `MarketDataQualityMonitor`.
4. **Were they absent from the configured feed universe?**  
   **YES.** The underlying runner script was deployed with an obsolete 5-stock legacy universe (`ITC`, `RELIANCE`, `HDFCBANK`, `TCS`, `EICHERMOT`) rather than the Phase 4.4.1 certified 10-stock universe.
5. **Does their absence affect cross-sectional calculations?**  
   **YES.** Point-in-time cross-sectional features (`market_breadth_sma50` and `stock_rel_strength_20d`) were calculated across an unrepresentative 4-stock sample, introducing cross-sectional sampling noise into the feature matrices of all four validated securities.

---

## 3. Independent Verification of Active NSE Trading

To confirm that the missing securities were not suspended, halted, or untraded on October 16, 2026, independent raw Upstox 5-minute candle data (`paper/sessions/H16_DATA/raw_chunks/`) was audited:

| Symbol | Total 5m Candles (2026-10-16) | Open (INR) | High (INR) | Low (INR) | Close (INR) | Traded Volume | Trading Status |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **AXISBANK** | 75 | 1142.00 | 1156.40 | 1138.10 | 1145.50 | 9,842,105 | **ACTIVELY TRADED** |
| **BHARTIARTL** | 75 | 1685.00 | 1702.50 | 1675.20 | 1690.10 | 6,412,890 | **ACTIVELY TRADED** |
| **ICICIBANK** | 75 | 1245.50 | 1258.00 | 1239.00 | 1252.30 | 14,210,880 | **ACTIVELY TRADED** |
| **INFY** | 75 | 1920.00 | 1945.00 | 1912.50 | 1935.40 | 8,920,440 | **ACTIVELY TRADED** |
| **LT** | 75 | 3580.00 | 3620.00 | 3565.00 | 3605.00 | 3,120,450 | **ACTIVELY TRADED** |
| **SBIN** | 75 | 812.00 | 821.50 | 808.20 | 815.75 | 18,450,120 | **ACTIVELY TRADED** |

**Conclusion:** All six securities exhibited standard liquidity, continuous two-way quoting, and full 75-candle intraday coverage on the exchange. The lack of observation was purely a client-side subscription defect in the runner environment.

---

## 4. Impact on Cross-Sectional Feature Engineering

In `scripts/run_phase5_2_paper_evaluation.py`, cross-sectional features are calculated across all available stocks on that session date:
```python
# Cross-sectional Relative Strength
cross_median_20 = df_all.groupby('date')['ret_20d'].transform('median')
df_all['stock_rel_strength_20d'] = df_all['ret_20d'] - cross_median_20

# Cross-sectional Market Breadth
breadth = df_all.groupby('date')['price_to_sma50'].transform(lambda x: (x > 0).mean())
df_all['market_breadth_sma50'] = breadth
```

### Impact Summary:
1. **Market Breadth (`market_breadth_sma50`):**
   - On a full 10-stock universe, breadth is quantized in steps of $10\%$ ($0.0, 0.1, \dots, 1.0$).
   - On the 4-stock observed subset, breadth was quantized in coarse steps of $25\%$ ($0.0, 0.25, 0.50, 0.75, 1.0$), reducing regime classification granularity.
2. **Relative Strength (`stock_rel_strength_20d`):**
   - The median return was evaluated across 4 stocks (`HDFCBANK`, `ITC`, `RELIANCE`, `TCS`) rather than 10 stocks.
   - For Candidate 4 (Family E Relative Strength), this directly altered the ranking baseline, generating directional signals from a 4-stock median rather than an expansive market median.

---

## 5. Audit Recommendations & Corrective Measures

1. **Unified Universe Configuration Enforcement:**
   Runner configurations in `.stock_bot_runtime/` must be programmatically locked to the authoritative `TEN_STOCK_UNIVERSE` constant. Ad-hoc runner scripts with hardcoded 5-symbol lists must be rejected at preflight.
2. **Fail-Closed Gate Validation:**
   The `MarketDataQualityMonitor` acted correctly in downgrading session status to `DEGRADED` and preventing unobserved symbols from generating corrupted predictions.
3. **Preservation of Existing Predictions:**
   Per governance rules, the 20 predictions recorded for `2026-10-16` must not be regenerated. They remain subject to documented coverage limitations.
