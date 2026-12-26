# PHASE 5.2.45 — BLOCK 5 POINT-IN-TIME DATA AVAILABILITY AUDIT

**Audit Standard:** Strict Point-in-Time Causality & Market Microstructure Verification  
**Audit Target:** `BLOCK_05_PREDICTION_LEDGER.csv` (Signal Date: November 18, 2026)  
**Recorded Signal Cutoff:** `2026-11-18 15:30:00 IST`  
**Finding:** **POINT-IN-TIME INTEGRITY CONCERN DOCUMENTED (Closing-Auction Dissemination Latency)**  
**Status:** Audit Preserved; Predictions Frozen Without Retrospective Modification  

---

## 1. Market Microstructure & Exchange Dissemination Timeline

In the National Stock Exchange of India (NSE), equity trading follows a strict post-close timeline:

| Time Interval (IST) | Exchange Session Phase | Market Activity & Price Formation | Data Availability to API Vendors |
| :--- | :--- | :--- | :--- |
| **09:15:00 – 15:30:00** | Regular Continuous Market | Order matching in continuous trading. Last trade at 15:29:59 is the LTP. | Real-time websocket ticks and 5m bars disseminated immediately. |
| **15:30:00 – 15:40:00** | Closing Price Calculation | NSE computes official Close as the volume-weighted average price (VWAP) of all trades executed between 15:00:00 and 15:30:00. | Official Close is NOT yet finalized. Last candle (15:25–15:30) is forming. |
| **15:40:00 – 16:00:00** | Post-Closing Session | Orders matched strictly at the official closing price determined at 15:40:00. | Closing price published. Upstox daily candle published between 15:38 and 15:45. |
| **16:00:00 – 18:30:00** | Post-Market Processing | Exchange clearing, provisional bhavcopy generation, index recalculation. | Official Bhavcopy finalized and archived. |

---

## 2. Feature-by-Feature Availability Analysis at `15:30:00 IST`

The Block 5 prediction models consume 24 daily engineered features (or 1 relative strength feature for Candidate 4). The table below audits whether each feature could genuinely have been known at exactly `2026-11-18 15:30:00 IST`:

| Feature Name | Feature Category | Underlying Price Inputs | Earliest Exchange Availability (IST) | Availability at 15:30:00 IST? | Point-in-Time Classification |
| :--- | :--- | :--- | :---: | :---: | :--- |
| `ret_1d` | Momentum | Nov 18 Close vs Nov 17 Close | **15:40:00 – 15:45:00** | **NO** | `LOOKAHEAD_10_15_MIN_LATENCY` |
| `ret_3d`, `ret_5d`, `ret_10d`, `ret_20d` | Momentum | Nov 18 Close vs Historical Closes | **15:40:00 – 15:45:00** | **NO** | `LOOKAHEAD_10_15_MIN_LATENCY` |
| `sma20`, `sma50` | Trend | 20-day / 50-day rolling Close | **15:40:00 – 15:45:00** | **NO** | `LOOKAHEAD_10_15_MIN_LATENCY` |
| `price_to_sma20`, `price_to_sma50` | Trend Ratio | Nov 18 Close / SMA | **15:40:00 – 15:45:00** | **NO** | `LOOKAHEAD_10_15_MIN_LATENCY` |
| `sma20_sma50_ratio` | Trend | SMA20 / SMA50 - 1.0 | **15:40:00 – 15:45:00** | **NO** | `LOOKAHEAD_10_15_MIN_LATENCY` |
| `trend_persistence_10d` | Momentum | 10-day rolling sign of `ret_1d` | **15:40:00 – 15:45:00** | **NO** | `LOOKAHEAD_10_15_MIN_LATENCY` |
| `rsi_14`, `rsi_7` | Mean Reversion | 14-day / 7-day Wilder RSI on Close | **15:40:00 – 15:45:00** | **NO** | `LOOKAHEAD_10_15_MIN_LATENCY` |
| `z_score_20`, `bb_pct_b`, `bb_bandwidth` | Volatility / Mean Rev | Rolling 20-day Close std & bands | **15:40:00 – 15:45:00** | **NO** | `LOOKAHEAD_10_15_MIN_LATENCY` |
| `ret_3d_zscore` | Volatility Adjusted | `ret_3d` / rolling std | **15:40:00 – 15:45:00** | **NO** | `LOOKAHEAD_10_15_MIN_LATENCY` |
| `rel_vol_20`, `vol_expansion` | Volume | Nov 18 Total Volume / 20d Volume SMA | **15:40:00 – 15:45:00** | **NO** | `LOOKAHEAD_10_15_MIN_LATENCY` |
| `vol_capitulation` | Volume / Return | Nov 18 Volume & Nov 18 `ret_1d` | **15:40:00 – 15:45:00** | **NO** | `LOOKAHEAD_10_15_MIN_LATENCY` |
| `obv_slope_5d` | Volume / Flow | Cumulative On-Balance Volume | **15:40:00 – 15:45:00** | **NO** | `LOOKAHEAD_10_15_MIN_LATENCY` |
| `atr_14_pct`, `realized_vol_20d` | Volatility | High, Low, Close range | **15:40:00 – 15:45:00** | **NO** | `LOOKAHEAD_10_15_MIN_LATENCY` |
| `vol_ratio_20_50` | Volatility Regime | ATR14 / ATR50 | **15:40:00 – 15:45:00** | **NO** | `LOOKAHEAD_10_15_MIN_LATENCY` |
| `stock_rel_strength_20d` (C4) | Relative Strength | 20-day return relative to universe | **15:40:00 – 15:45:00** | **NO** | `LOOKAHEAD_10_15_MIN_LATENCY` |

---

## 3. Audit Verdict on Point-in-Time Availability

1. **Technical Discrepancy:**
   - The ledger records `prediction_timestamp = 2026-11-18T15:30:00+05:30`.
   - The input features utilize the **official daily close** and **total daily volume**, which are finalized by NSE between 15:40:00 and 15:45:00 IST.
   - Consequently, there is an operational **dissemination latency gap of 10 to 15 minutes**.
2. **Economic Causality & Execution Reality:**
   - Crucially, the modeled entry occurs at **09:15:00 IST on the following trading day (November 19, 2026)**.
   - Between 15:45:00 IST on Nov 18 and 09:15:00 IST on Nov 19, the market is closed for **17.5 hours** overnight.
   - Therefore, while the features could not have been computed at exactly 15:30:00 IST, they were **100% available and settled overnight**, more than 17 hours before the modeled trade entry at 09:15:00 IST!
   - There is **zero lookahead into November 19 market prices**.
3. **Governance Action:**
   - In accordance with audit rules, the original Block 5 prediction ledger remains **strictly unchanged** (SHA-256: `384862c8b31c...`).
   - For all future blocks (Block 6+), the nominal prediction timestamp convention should be standardized to **`15:45:00 IST` (Post-Market Close Auction Finalization)** to align timestamp semantics with data dissemination physics.
