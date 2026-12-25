# Indicator Warm-Up Policy (Phase 1 — Decision & Convergence Standards)

> **MANDATORY BOOTSTRAP POLICY:** All live and backtest computation of registered `IndicatorEngine` (`market/indicators/engine.py`) features **MUST bootstrap from at least 4 prior full sessions of 5-minute IST candles (`4 * 75 = 300` prior bars), with 7 prior sessions (`7 * 75 = 525` prior bars) recommended** whenever history allows. Passing partial sessions violates session-reset invariants (`vwap`, `opening_range_*`, `previous_day_*`) and leaves slow IIR recursion error above convergence tolerances.

## 1. Tolerance Definitions

| Standard | Name | Relative Error Bound | Enforcement Context |
| --- | --- | ---: | --- |
| **Decision Tolerance** | `DECISION_WARMUP_TOLERANCE` | **`1e-6`** (`0.0001%`) | Minimum requirement for live intraday signal generation & order/risk sizing (`ema_50` worst recursive bound requires `<= 230` measured / `240` policy bars -> covered by **4 prior sessions = 300 bars**). |
| **Full-Convergence Tolerance** | `FULL_CONVERGENCE_WARMUP_TOLERANCE` | **`1e-9`** (`0.0000001%`) | Audit, parity, and bit-deterministic research standard (`ema_50` worst measured requires `<= 415` measured / `450` policy bars -> covered comfortably by **7 prior sessions = 525 bars**, leaving `<= 1.83e-11` residual error). |

Formula & API: `market.indicators.engine.warmup_bars_required(feature, tol=1e-6)` (re-exported by `backtesting.leakage_audit`).

## 2. Recursive Features: Empirical Bar Counts vs Policy Helper

Measured empirically across 1,500-bar (20-session) 5-minute OHLCV slices on both:
1. Real NSE data (`RELIANCE`, ending `2026-12-08 15:20:00+05:30` from `ohlcv_5m_20220101_20261208.parquet`)
2. Synthetic random-walk multi-session series (`n=1,500`, 75 bars/day IST)

comparing truncated trailing windows `H` against the full 1,500-bar reference at the terminal bar.

| Recursive Feature | Decay Rule | Real NSE (`<= 1e-6`) | Synthetic (`<= 1e-6`) | Policy `warmup_bars_required(..., 1e-6)` | Real NSE (`<= 1e-9`) | Synthetic (`<= 1e-9`) | Policy `warmup_bars_required(..., 1e-9)` | Max Err @ 4 Sessions (`300` bars) | Max Err @ 7 Sessions (`525` bars) |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `ema_9` | `alpha = 2/10 = 0.2000` | 32 bars (0.43d) | 36 bars (0.48d) | **45 bars** | 64 bars (0.85d) | 70 bars (0.93d) | **80 bars** | `0.00e+00` | `0.00e+00` |
| `ema_20` | `alpha = 2/21 = 0.0952` | 66 bars (0.88d) | 90 bars (1.20d) | **100 bars** | 155 bars (2.07d) | 170 bars (2.27d) | **180 bars** | `7.05e-16` | `0.00e+00` |
| `ema_50` | `alpha = 2/51 = 0.0392` | 210 bars (2.80d) | 230 bars (3.07d) | **240 bars** | 380 bars (5.07d) | 415 bars (5.53d) | **450 bars** | `4.71e-08` | `1.83e-11` |
| `rsi_14` | Wilder `alpha = 1/14 = 0.0714` | 220 bars (2.93d) | 175 bars (2.33d) | **225 bars** | 300 bars (4.00d) | 285 bars (3.80d) | **315 bars** | `1.79e-10` | `0.00e+00` |
| `macd` | `EMA(12) - EMA(26)` | 190 bars (2.53d) | 225 bars (3.00d) | **230 bars** | 275 bars (3.67d) | 300 bars (4.00d) | **320 bars** | `6.52e-10` | `0.00e+00` |
| `macd_signal` | `EMA(9)` on `macd` | 190 bars (2.53d) | 220 bars (2.93d) | **230 bars** | 275 bars (3.67d) | 300 bars (4.00d) | **320 bars** | `8.51e-10` | `0.00e+00` |
| `macd_histogram` | `macd - macd_signal` | 205 bars (2.73d) | 220 bars (2.93d) | **230 bars** | 275 bars (3.67d) | 290 bars (3.87d) | **320 bars** | `9.60e-10` | `0.00e+00` |
| `atr_14` | Wilder `alpha = 1/14 = 0.0714` | 175 bars (2.33d) | 180 bars (2.40d) | **190 bars** | 275 bars (3.67d) | 270 bars (3.60d) | **300 bars** | `4.31e-10` | `0.00e+00` |

## 3. Finite-Window, Intraday Reset & Prior-Session Minimum Bars

For non-recursive features, exact equality (`err = 0.0` for all `tol`) is reached as soon as the full lookback / IST day boundary is covered:

| Category | Features | Minimum Bars (`warmup_bars_required`) | Notes |
| --- | --- | ---: | --- |
| **Prior-Session** | `previous_day_high`, `previous_day_low` | **150** (2 full 5m IST sessions) | Requires complete prior IST day plus active day from `09:15`. |
| **Session-Reset** | `vwap`, `vwap_distance_pct`, `opening_range_high`, `opening_range_low`, `opening_range_width` | **75** (1 full 5m IST session) | Resets daily at `09:15 IST`; starting mid-session corrupts intraday VWAP & ORB. |
| **Rolling (21-bar)** | `support_20`, `resistance_20`, `distance_to_support_pct`, `distance_to_resistance_pct`, `retest_up`, `retest_down`, `retest_level`, `retest_distance_pct`, `rvol_20`, `realized_volatility_20` | **21** | Uses `shift(1)` + 20-bar rolling lookback (or 20 lagged returns). |
| **Rolling (20-bar)** | `sma`, `bb_middle`, `bb_upper`, `bb_lower`, `bb_width` | **20** | Exact 20-bar rolling close window. |
| **Rolling (<=15-bar)** | `roc_14` (`15`), `swing_high` (`5`), `swing_low` (`5`), `higher_high` (`2`), `higher_low` (`2`), `lower_high` (`2`), `lower_low` (`2`), `volume_change_1` (`2`) | **2–15** | Zero recursion tail. |

## 4. Operational Enforcement Rule

1. **Live Runner / Paper / Replay Engine:** Always prepend **at least 4 complete prior IST sessions (minimum) and 7 prior sessions (recommended)** of 5-minute candles before invoking `IndicatorEngine.calculate(...)` on the active trading day.
2. **Walk-Forward / Backtest Windows:** When slicing out-of-sample test intervals, strip decision rows inside the warm-up prefix or pass `warmup_bars_required("ema_50", FULL_CONVERGENCE_WARMUP_TOLERANCE)` (= 450 bars; 7 sessions = 525 bars) of pre-window history before scoring features.
3. **See Also:** Detailed full-table residuals are archived in [FEATURE_WARMUP.md](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/docs/phase1/FEATURE_WARMUP.md).
