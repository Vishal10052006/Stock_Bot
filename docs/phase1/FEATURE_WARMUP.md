# Registered Indicator Warm-Up & Recursion Convergence (`IndicatorEngine`)

Measured empirically via `backtesting.leakage_audit.audit_feature_warmup_convergence` on a 1,200-bar (16 full IST 5-min sessions) synthetic OHLCV series ending at index `1199`, comparing suffix lengths `[50, 100, 150, 225, 300, 500, 750]` against full 1,200-bar history.

| Feature | Classification | Rel Err @ H=50 (1N) | Rel Err @ H=100 (2N) | Rel Err @ H=225 (3d) | Rel Err @ H=500 (10N) | Min Bars (`<= 1e-9`) |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| `atr_14` | Recursive (IIR/EMA) | 7.19e-03 | 1.85e-04 | 1.45e-08 | 0.00e+00 | 300 |
| `bb_lower` | Finite Rolling Window | 1.06e-13 | 1.12e-13 | 1.13e-13 | 6.90e-14 | 20 |
| `bb_middle` | Finite Rolling Window | 0.00e+00 | 2.12e-16 | 0.00e+00 | 0.00e+00 | 20 |
| `bb_upper` | Finite Rolling Window | 1.05e-13 | 1.11e-13 | 1.12e-13 | 6.81e-14 | 20 |
| `bb_width` | Finite Rolling Window | 1.69e-11 | 1.79e-11 | 1.81e-11 | 1.10e-11 | 20 |
| `distance_to_resistance_pct` | Finite Rolling Window | 0.00e+00 | 0.00e+00 | 0.00e+00 | 0.00e+00 | 21 |
| `distance_to_support_pct` | Finite Rolling Window | 0.00e+00 | 0.00e+00 | 0.00e+00 | 0.00e+00 | 21 |
| `ema_20` | Recursive (IIR/EMA) | 2.40e-05 | 1.02e-07 | 1.27e-15 | 0.00e+00 | 225 |
| `ema_50` | Recursive (IIR/EMA) | 4.14e-04 | 1.31e-04 | 6.17e-07 | 1.04e-11 | 500 |
| `ema_9` | Recursive (IIR/EMA) | 8.15e-09 | 3.64e-13 | 0.00e+00 | 0.00e+00 | 100 |
| `higher_high` | Finite Rolling Window | 0.00e+00 | 0.00e+00 | 0.00e+00 | 0.00e+00 | 2 |
| `higher_low` | Finite Rolling Window | 0.00e+00 | 0.00e+00 | 0.00e+00 | 0.00e+00 | 2 |
| `lower_high` | Finite Rolling Window | 0.00e+00 | 0.00e+00 | 0.00e+00 | 0.00e+00 | 2 |
| `lower_low` | Finite Rolling Window | 0.00e+00 | 0.00e+00 | 0.00e+00 | 0.00e+00 | 2 |
| `macd` | Recursive (IIR/EMA) | 3.06e-02 | 4.89e-04 | 1.27e-08 | 0.00e+00 | 300 |
| `macd_histogram` | Recursive (IIR/EMA) | 1.85e-01 | 2.56e-03 | 6.66e-08 | 0.00e+00 | 500 |
| `macd_signal` | Recursive (IIR/EMA) | 5.19e-02 | 7.90e-04 | 2.05e-08 | 0.00e+00 | 300 |
| `opening_range_high` | Session-Reset (IST Day) | inf | 0.00e+00 | 0.00e+00 | 0.00e+00 | 1 full day (from 09:15) |
| `opening_range_low` | Session-Reset (IST Day) | inf | 0.00e+00 | 0.00e+00 | 0.00e+00 | 1 full day (from 09:15) |
| `opening_range_width` | Session-Reset (IST Day) | inf | 0.00e+00 | 0.00e+00 | 0.00e+00 | 1 full day (from 09:15) |
| `previous_day_high` | Prior-Session (IST Day-1) | inf | 1.99e-03 | 0.00e+00 | 0.00e+00 | 2 full days (150 bars @ 5m) |
| `previous_day_low` | Prior-Session (IST Day-1) | inf | 0.00e+00 | 0.00e+00 | 0.00e+00 | 2 full days (150 bars @ 5m) |
| `realized_volatility_20` | Finite Rolling Window | 3.47e-16 | 1.73e-16 | 6.94e-16 | 8.67e-16 | 21 |
| `resistance_20` | Finite Rolling Window | 0.00e+00 | 0.00e+00 | 0.00e+00 | 0.00e+00 | 21 |
| `retest_distance_pct` | Finite Rolling Window | 0.00e+00 | 0.00e+00 | 0.00e+00 | 0.00e+00 | 21 |
| `retest_down` | Finite Rolling Window | 0.00e+00 | 0.00e+00 | 0.00e+00 | 0.00e+00 | 21 |
| `retest_level` | Finite Rolling Window | 0.00e+00 | 0.00e+00 | 0.00e+00 | 0.00e+00 | 21 |
| `retest_up` | Finite Rolling Window | 0.00e+00 | 0.00e+00 | 0.00e+00 | 0.00e+00 | 21 |
| `roc_14` | Finite Rolling Window | 0.00e+00 | 0.00e+00 | 0.00e+00 | 0.00e+00 | 15 |
| `rsi_14` | Recursive (IIR/EMA) | 1.51e-02 | 6.36e-05 | 6.49e-08 | 4.37e-16 | 300 |
| `rvol_20` | Finite Rolling Window | 0.00e+00 | 0.00e+00 | 0.00e+00 | 0.00e+00 | 21 |
| `sma` | Finite Rolling Window | 0.00e+00 | 2.12e-16 | 0.00e+00 | 0.00e+00 | 20 |
| `support_20` | Finite Rolling Window | 0.00e+00 | 0.00e+00 | 0.00e+00 | 0.00e+00 | 21 |
| `swing_high` | Finite Rolling Window | 0.00e+00 | 0.00e+00 | 0.00e+00 | 0.00e+00 | 5 |
| `swing_low` | Finite Rolling Window | 0.00e+00 | 0.00e+00 | 0.00e+00 | 0.00e+00 | 5 |
| `volume_change_1` | Finite Rolling Window | 0.00e+00 | 0.00e+00 | 0.00e+00 | 0.00e+00 | 2 |
| `vwap` | Session-Reset (IST Day) | 2.37e-03 | 0.00e+00 | 0.00e+00 | 0.00e+00 | 1 full day (from 09:15) |
| `vwap_distance_pct` | Session-Reset (IST Day) | 1.33e-01 | 0.00e+00 | 0.00e+00 | 0.00e+00 | 1 full day (from 09:15) |

## Key Takeaways

- **Zero lookahead:** All 38 registered features pass strict prefix invariance (`rtol=1e-9`) across all cuts, including inside warm-up.
- **Recursive indicators (`ema_50`, `macd*`, `rsi_14`, `atr_14`):** At `N=50`..`2N=100`, IIR tail residuals are `1e-5..5e-2`; by `H=500` (`10 * max_period`), all recursive features converge within `<= 1e-9`.
- **Session-reset features (`vwap`, `opening_range_*`, `previous_day_*`):** Require complete IST trading day(s) starting at `09:15`; feeding partial sessions truncates same-day VWAP and previous-day bounds.
