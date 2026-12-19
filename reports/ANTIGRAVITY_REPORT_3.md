# Antigravity Report 3 — Test Isolation, Gate Diagnostic, Pre-Risk Signal Event Study & Entry-Counted Summary

**Branch:** `feat/realistic-costs-slippage-crosscheck`  
**Date:** 2026-12-19  
**Mode:** Diagnostics only (no strategy, risk, or sizing behavior changes; no tuning).

---

## Executive Summary

1. **Task 1 (Test Isolation & SHORT Cost Test):** Made `ExperimentRegistry` path injectable via `STOCK_BOT_EXPERIMENT_REGISTRY_PATH` (and `path: str | Path | None = None`) in `experiments/registry.py`, and updated `tests/research/test_strategy_hypothesis_builder.py::test_controlled_backtest_bridge_against_real_dataset` to use `tmp_path`. Added `test_short_round_trip_applies_stt_on_entry_sell_and_stamp_on_exit_buy` in `tests/backtesting/test_realistic_costs.py`. Full `pytest -q`: **5617 passed, 61 failed, 2 deselected** (vs baseline `5590 passed, 60 failed, 2 deselected`; `test_controlled_backtest_bridge_against_real_dataset` now **passes**, and the +1 failure is an unrelated 10s HTTP timeout in `tests/test_autonomous_background_learner.py::test_desktop_server_autonomous_learning_endpoints` on `desktop/server.py`).
2. **Task 2 (Gate Diagnostic):** Out of **6,674** rejected signals in the 2022–2026 5m OOS folds (`NEXT_BAR_OPEN`, `1.0x` slippage), **6,660 (99.79%) occurred with NO open position (`open_positions == 0`)**. Because `risk_per_trade = 0.5%` divided by tight 5m stop distances yields a **median `proposed_notional / equity = 1.5538x`** (range `0.6816x` to `12.2450x`), almost every single signal violates the `0.75x` gross exposure cap on its own. **6,669 / 6,674 (99.93%)** would fit if `qty` were clamped to the remaining `75%` capacity.
3. **Task 3 (Signal Event Study — Pre-Risk, Next-Bar Open):** Across **6,611** OOS signals before risk gating, gross forward returns from next-bar open are **statistically indistinguishable from zero** at all horizons (`+1b: -0.149 bps, t=-0.718`; `+3b: -0.004 bps, t=-0.009`; `+6b: +0.260 bps, t=+0.346`; `+12b: +0.555 bps, t=+0.411` with day-clustered SEs). Every horizon's mean is **far below** the estimated round-trip statutory cost alone (**`4.95 bps`** at median trade notional `₹337,005.61`, excluding slippage). Thus, relaxing the 75% cap would not make the strategy profitable—the raw pre-risk signal has ~0 bps gross edge.
4. **Task 4 (Entry-Counted Phase 4 Summary):** Counting unique entries (rather than partial-exit legs), `LEGACY_SAME_BAR_CLOSE` had **7 entries** (`-₹959.64`), `REALISTIC_SAME_BAR_CLOSE` had **7 entries** (`-₹2,569.17`), `REALISTIC_NEXT_BAR_OPEN` had **9 entries** (`-₹8,058.84`), and `REALISTIC_DELAY_2_BARS` had **9 entries** (`-₹5,159.50`).
5. **Task 5 (Spec Update):** Updated `TRADING_SPECIFICATION.md` §31 (v1.1) to document `FillTimingMode` (`SAME_BAR_CLOSE`, `NEXT_BAR_OPEN`, `DELAY_N_BARS`).

---

## Task 1: Test Isolation & SHORT Round-Trip Cost Test

- **Changes:**
  - `experiments/registry.py`: `ExperimentRegistry.__init__(self, path: str | Path | None = None)` checks `STOCK_BOT_EXPERIMENT_REGISTRY_PATH` env var before falling back to `DEFAULT_EXPERIMENT_REGISTRY_PATH`.
  - `tests/research/test_strategy_hypothesis_builder.py`: `test_controlled_backtest_bridge_against_real_dataset(tmp_path: Path)` passes `experiment_registry=ExperimentRegistry(path=tmp_path / "experiments.jsonl")`.
  - `tests/backtesting/test_realistic_costs.py`: Added `test_short_round_trip_applies_stt_on_entry_sell_and_stamp_on_exit_buy` verifying `SELL` entry (`STT=₹50.00`, `stamp=₹0.00`, `total=₹81.08` on `100 @ 2000`) and `BUY` cover (`STT=₹0.00`, `stamp=₹5.97`, `total=₹37.02` on `100 @ 1990`), plus end-to-end `HistoricalBacktestEngine` SHORT trade accounting.
- **Test Results:**
  - Isolated check (`test_controlled_backtest_bridge_against_real_dataset` + `test_realistic_costs.py`): **11 passed in 4.57s**.
  - Full suite (`.venv/bin/pytest -q`): **61 failed, 5617 passed, 2 deselected, 99 warnings in 1954.31s (0:32:34)** vs baseline **60 failed, 5590 passed, 2 deselected**.
  - Note on the 61st failure: `test_controlled_backtest_bridge_against_real_dataset` **passed**; the 1 difference vs baseline is `tests/test_autonomous_background_learner.py::test_desktop_server_autonomous_learning_endpoints`, which timed out (`TimeoutError: timed out` after 10s) on `POST /api/autonomous-learning/run` against `desktop/server.py` (verified in isolation: `1 failed in 20.68s`).

---

## Task 2: Gate Diagnostic (2022–2026 OOS Folds, `NEXT_BAR_OPEN`, `1.0x` Slippage)

```text
Total rejected signals: 6674
Rejections by reason: {'Maximum gross exposure would be exceeded.': 6610, 'Symbol already has an open position.': 4, 'Maximum open positions reached.': 1, 'Daily loss limit reached.': 59}
Rejections with NO open position (open_positions == 0): 6660 / 6674
Signals that would fit if qty clamped to remaining 75% capacity: 6669 / 6674
proposed_notional / equity distribution: min=0.6816, p10=1.1231, p25=1.3134, median=1.5538, p75=1.8556, p90=2.2239, max=12.2450
```

Sample 10 rejected records:
```text
 fold    symbol                 timestamp  proposed_qty  proposed_notional   equity  open_gross_exposure  open_positions  remaining_capacity  notional_to_equity  would_fit_if_clamped                          rejection_reason
    1 ICICIBANK 2024-12-19T05:15:00+00:00         452.0          583690.20 500000.0                  0.0               0            375000.0            1.167380                  True Maximum gross exposure would be exceeded.
    1      INFY 2024-12-19T06:00:00+00:00         343.0          663859.35 500000.0                  0.0               0            375000.0            1.327719                  True Maximum gross exposure would be exceeded.
    1       TCS 2024-12-19T06:15:00+00:00         161.0          691889.45 500000.0                  0.0               0            375000.0            1.383779                  True Maximum gross exposure would be exceeded.
    1       TCS 2024-12-19T06:20:00+00:00         166.0          712737.60 500000.0                  0.0               0            375000.0            1.425475                  True Maximum gross exposure would be exceeded.
    1      INFY 2024-12-19T06:25:00+00:00         374.0          722624.10 500000.0                  0.0               0            375000.0            1.445248                  True Maximum gross exposure would be exceeded.
    1       TCS 2024-12-19T06:25:00+00:00         174.0          746573.10 500000.0                  0.0               0            375000.0            1.493146                  True Maximum gross exposure would be exceeded.
    1      INFY 2024-12-19T06:30:00+00:00         370.0          713545.00 500000.0                  0.0               0            375000.0            1.427090                  True Maximum gross exposure would be exceeded.
    1       TCS 2024-12-19T06:30:00+00:00         280.0         1202250.00 500000.0                  0.0               0            375000.0            2.404500                  True Maximum gross exposure would be exceeded.
    1       TCS 2024-12-19T07:15:00+00:00         182.0          777868.00 500000.0                  0.0               0            375000.0            1.555736                  True Maximum gross exposure would be exceeded.
    1       TCS 2024-12-19T07:20:00+00:00         185.0          791041.50 500000.0                  0.0               0            375000.0            1.582083                  True Maximum gross exposure would be exceeded.
```

---

## Task 3: Signal Event Study (OOS Pre-Risk, Next-Bar Open, Day-Clustered SEs)

- **Cost Benchmark:** Median trade notional (`REALISTIC_NEXT_BAR_OPEN`) = `₹337,005.61` -> estimated round-trip statutory cost = **`4.95 bps`** (excluding slippage).

### Overall (`n = 6,611`)
| Horizon | n | Mean (bps) | Median (bps) | Hit Rate | Std (bps) | Day-Clustered t-stat | vs 4.95 bps Statutory Cost |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| +1 bar | 6611 | -0.149 | -0.597 | 0.4662 | 15.941 | -0.718 | -5.10 bps |
| +3 bars | 6611 | -0.004 | -0.701 | 0.4775 | 26.736 | -0.009 | -4.95 bps |
| +6 bars | 6611 | +0.260 | -1.488 | 0.4750 | 36.321 | +0.346 | -4.69 bps |
| +12 bars | 6611 | +0.555 | -2.471 | 0.4697 | 49.553 | +0.411 | -4.40 bps |

### By Fold
```text
Fold 1 (n=1670): +1b=-0.40 (t=-0.93, hit=0.475) | +3b=-0.72 (t=-0.65, hit=0.489) | +6b=-0.84 (t=-0.48, hit=0.488) | +12b=-1.75 (t=-0.60, hit=0.457)
Fold 2 (n=677):  +1b=-0.16 (t=-0.35, hit=0.470) | +3b=-0.26 (t=-0.24, hit=0.471) | +6b=-1.24 (t=-0.88, hit=0.465) | +12b=-2.53 (t=-1.28, hit=0.448)
Fold 3 (n=835):  +1b=-0.36 (t=-0.80, hit=0.450) | +3b=-0.68 (t=-0.75, hit=0.456) | +6b=-1.85 (t=-1.27, hit=0.436) | +12b=-4.75 (t=-2.24, hit=0.429)
Fold 4 (n=2038): +1b=0.15  (t=0.37, hit=0.474)  | +3b=0.50  (t=0.57, hit=0.487)  | +6b=1.48  (t=0.97, hit=0.481)  | +12b=3.90  (t=1.33, hit=0.479)
Fold 5 (n=1391): +1b=-0.16 (t=-0.33, hit=0.451) | +3b=0.64  (t=0.66, hit=0.465)  | +6b=1.78  (t=1.25, hit=0.479)  | +12b=3.10  (t=1.14, hit=0.507)
```

### By Time of Day (Open Hour `09:15–10:15 IST` vs Rest)
```text
OPEN_HOUR   + 1b: n=614,  mean=0.163,  median=0.000,  hit=0.4951, std=19.534, t_clust=0.187
OPEN_HOUR   + 3b: n=614,  mean=1.317,  median=0.000,  hit=0.4951, std=29.496, t_clust=0.813
OPEN_HOUR   + 6b: n=614,  mean=1.889,  median=1.008,  hit=0.5065, std=40.204, t_clust=0.876
OPEN_HOUR   +12b: n=614,  mean=1.280,  median=1.615,  hit=0.5114, std=50.064, t_clust=0.421
REST_OF_DAY + 1b: n=5997, mean=-0.181, median=-0.634, hit=0.4632, std=15.528, t_clust=-0.832
REST_OF_DAY + 3b: n=5997, mean=-0.140, median=-0.736, hit=0.4757, std=26.436, t_clust=-0.289
REST_OF_DAY + 6b: n=5997, mean=0.093,  median=-1.633, hit=0.4717, std=35.900, t_clust=0.116
REST_OF_DAY +12b: n=5997, mean=0.481,  median=-2.840, hit=0.4654, std=49.504, t_clust=0.330
```

### By Symbol
```text
AXISBANK   (n= 765): +1b=-0.04 (t=-0.08) | +3b=-0.87 (t=-0.77) | +6b=-2.19 (t=-1.28) | +12b=-2.36 (t=-0.75)
BHARTIARTL (n= 601): +1b=-0.79 (t=-1.20) | +3b=-1.65 (t=-1.29) | +6b=-2.87 (t=-1.26) | +12b=-2.18 (t=-0.61)
HDFCBANK   (n= 494): +1b=-0.08 (t=-0.12) | +3b=-0.78 (t=-0.59) | +6b=-0.54 (t=-0.28) | +12b=-1.50 (t=-0.54)
ICICIBANK  (n= 492): +1b=-0.23 (t=-0.38) | +3b=0.42  (t=0.31)  | +6b=1.05  (t=0.49)  | +12b=2.97  (t=0.86)
INFY       (n= 807): +1b=-0.06 (t=-0.11) | +3b=-0.53 (t=-0.47) | +6b=1.18  (t=0.58)  | +12b=-0.60 (t=-0.18)
ITC        (n= 436): +1b=-0.73 (t=-0.70) | +3b=-0.65 (t=-0.30) | +6b=-1.76 (t=-0.58) | +12b=-3.97 (t=-1.03)
LT         (n= 779): +1b=0.77  (t=1.54)  | +3b=1.11  (t=0.90)  | +6b=2.21  (t=1.05)  | +12b=2.88  (t=0.78)
RELIANCE   (n= 600): +1b=-1.14 (t=-2.17) | +3b=-0.36 (t=-0.29) | +6b=0.28  (t=0.15)  | +12b=5.42  (t=1.59)
SBIN       (n= 839): +1b=0.04  (t=0.07)  | +3b=0.70  (t=0.69)  | +6b=0.61  (t=0.38)  | +12b=1.33  (t=0.45)
TCS        (n= 798): +1b=0.11  (t=0.17)  | +3b=1.59  (t=1.03)  | +6b=2.86  (t=1.34)  | +12b=2.09  (t=0.59)
```

---

## Task 4: Phase 4 Results Counting ENTRIES (Not Partial-Exit Legs)

| Mode | Entries | Legs | Win Rate (by Entry) | Expectancy / Entry | Gross PnL | Fees | Slippage | Net PnL |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| `LEGACY_SAME_BAR_CLOSE` | 7 | 8 | 0.4286 | -137.09 | 2374.50 | 952.61 | 2381.53 | -959.64 |
| `REALISTIC_SAME_BAR_CLOSE` | 7 | 8 | 0.2857 | -367.02 | 2374.30 | 1198.29 | 3745.18 | -2569.17 |
| `REALISTIC_NEXT_BAR_OPEN` | 9 | 10 | 0.2222 | -895.43 | -348.23 | 1536.89 | 6173.72 | -8058.84 |
| `REALISTIC_DELAY_2_BARS` | 9 | 10 | 0.4444 | -573.28 | 817.02 | 1537.25 | 4439.27 | -5159.50 |

---

## Task 5: `TRADING_SPECIFICATION.md` §31 Update

Updated §31 (`v1.1`, `2026-12-19`) to explicitly include `FillTimingMode` (`SAME_BAR_CLOSE` legacy default, `NEXT_BAR_OPEN`, `DELAY_N_BARS`).

---

## Risks & Anything Still Unproven

1. **Zero Gross Alpha in Current Strategy Signals:** Across 6,611 OOS events, the pre-risk signal has ~0 bps gross return (`t <= 0.411`) and cannot cover `4.95 bps` statutory costs, let alone dynamic slippage.
2. **Sizing vs Exposure Cap Structural Mismatch:** `risk_per_trade=0.5%` with tight 5m stops generates `1.55x` median notional/equity, causing 99.79% of rejections even with zero open positions.
3. **Unproven:** Whether an ML-filtered subset (e.g. high-probability regime/prediction filter) or wider-stop / longer-horizon signal has positive gross expectancy above `4.95 bps` + slippage.
