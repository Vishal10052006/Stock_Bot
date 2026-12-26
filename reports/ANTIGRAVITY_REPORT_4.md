# Antigravity Report 4 — 100k Capital Audit, Cost-in-R, Candidate/Labeling v1.1, Manual-Delay & Limit-Order Studies

**Branch:** `feat/realistic-costs-slippage-crosscheck`  
**Date:** 2026-12-20  
**Mode:** Diagnostics & opt-in `v1.1` additions only (no defaults changed, no strategy/risk/sizing changes, no model training).

---

## Executive Summary

1. **Task 1 (`test_desktop_server_autonomous_learning_endpoints`):** Fails **3/3 times** on the baseline commit `08f108a` (`AssertionError: assert None is not None` on `best_strategy`, `2.76s–3.65s`) and **3/3 times** on this branch (`TimeoutError: timed out` after 10s due to pre-existing uncommitted `desktop/server.py` changes, `16.90s–17.23s`). It is **pre-existing and deterministic in isolation** (not caused by `backtesting/`).
2. **Task 2 (`NEXT_BAR_OPEN` Walk-Forward at `100k` vs `500k`):** At `100,000` INR spec capital, `10` entries (`11` legs) net **`-₹1,719.29`** (`gross=+₹308.22`, `fees=₹736.46`, `slippage=₹1,291.06`) with **`eff_stat_rt_bps = 10.84 bps`** and **`eff_total_rt_bps = 29.85 bps`** — more than double the statutory bps at `500k` (`5.01 bps`) because Upstox's `₹20`/order flat cap (`₹47.20` RT incl. GST) dominates smaller `~₹70k` notionals.
3. **Task 3 (Cost-in-R at `100k` / `75k` cap, `n = 6,611`):** Median stop distance is `32.21 bps`; median modeled round-trip friction is `18.58 bps` (`9.90` statutory + `8.67` slippage). **Median `cost_in_R = 0.5924 R`** (`p25=0.5106`, `p75=0.6957`). For a `1.5R` target, the **median breakeven hit rate is `63.70%`** (vs `40.0%` zero-cost breakeven).
4. **Task 4 & 5 (Opt-in `structure_atr_v1.1` / `NEXT_BAR_OPEN` & Label Distributions):** Added opt-in `CandidateConfig.v1_1()` (`NEXT_BAR_OPEN`, stop recomputed from `t+1` open using decision-bar ATR/structure, labeling strictly after `t+1`). `v1.0` (`DECISION_CLOSE`) remains untouched. On `n=6,611` OOS candidates: `v1.0` has `15.04% LONG_SUCCESS`, `10.13% SHORT_SUCCESS`, `74.83% NO_EDGE`; `v1.1` has `15.32% LONG_SUCCESS`, `10.65% SHORT_SUCCESS`, `74.03% NO_EDGE` — far below the `63.70%` breakeven hit rate.
5. **Task 7 (Manual-Delay Event Study, `N = 1, 2, 3`):** Gross mean returns from `open_{t+N}` across `+3/+6/+12` bars range from `-0.06 bps` to `+2.54 bps` (`|t| <= 1.16`), vs `18.58 bps` modeled round-trip cost.
6. **Task 8 (Limit-Order Fill Study, `limit = close_t`, valid 2 bars):** Severe **adverse selection** — at `N=1 STRICT` (`96.88%` fill), **FILLED** trades net **`-10.46 bps`** (after statutory costs) while **MISSED** trades average **`+14.16 bps`** (`N=2 STRICT`: `-16.40` vs `+2.08`; `N=3 STRICT`: `-19.75` vs `-0.17`).
7. **Task 9 (Executability Audit at `100k` / `75k` cap):** `100%` (`6,611/6,611`) of signals produce `>= 1` share after clamping (`min=17`, `median=55`, `max=295`), but clamping `1.55x` median notional to `0.75x` cuts **median planned risk from `₹500` to `₹238.70`**.
8. **Task 6 & 10:** Updated `TRADING_SPECIFICATION.md` §31 with `structure_atr_v1.1` and designed the manual-execution recommendation payload schema mapping existing `RecommendationRecord` fields vs missing fields.

---

## Task 1: `test_desktop_server_autonomous_learning_endpoints` (3x Runs Each)

| Environment | Run 1 | Run 2 | Run 3 | Failure Reason |
| --- | --- | --- | --- | --- |
| **Baseline `08f108a` (worktree)** | FAIL (`3.65s`, call `1.06s`) | FAIL (`2.76s`, call `0.76s`) | FAIL (`2.82s`, call `0.76s`) | `AssertionError: assert None is not None` (`status_data["best_strategy"]`) |
| **Current branch (with dirty `desktop/`)** | FAIL (`17.23s`, call `13.72s`) | FAIL (`17.00s`, call `13.60s`) | FAIL (`16.90s`, call `13.35s`) | `TimeoutError: timed out` (10s HTTP timeout on `/api/autonomous-learning/run`) |

**Verdict:** Pre-existing deterministic failure on `08f108a` (state/timing-dependent in full suite; fails 3/3 in isolation on both `08f108a` and current branch).

---

## Task 2: `NEXT_BAR_OPEN` Walk-Forward (`100,000` vs `500,000` INR)

```text
Equity=100,000: entries=10 (legs=11), gross=308.22, fees=736.46, slippage=1291.06, net=-1719.29, eff_stat_rt_bps=10.84, eff_total_rt_bps=29.85
  Rejections: {'Maximum gross exposure would be exceeded.': 6609, 'Symbol already has an open position.': 4, 'Maximum open positions reached.': 1, 'Daily loss limit reached.': 59}
Equity=500,000: entries=9 (legs=10), gross=-348.23, fees=1536.89, slippage=6173.72, net=-8058.84, eff_stat_rt_bps=5.01, eff_total_rt_bps=25.12
  Rejections: {'Maximum gross exposure would be exceeded.': 6610, 'Symbol already has an open position.': 4, 'Maximum open positions reached.': 1, 'Daily loss limit reached.': 59}
```

---

## Task 3: Cost-in-R Diagnostic (`100k` Spec Capital, `75k` Cap, `n = 6,611`)

```text
--- OVERALL (n=6611) ---
  stop_bps    : min=3.6358, p25=26.9351, median=32.2092, p75=38.0801, max=77.9160
  stat_bps    : min=9.8401, p25=9.8623, median=9.8959, p75=9.9371, max=10.9806
  slip_bps    : min=4.0080, p25=7.3732, median=8.6726, p75=10.5368, max=62.8104
  tot_cost_bps: min=13.8796, p25=17.2869, median=18.5791, p75=20.4487, max=72.7221
  cost_in_r   : min=0.2203, p25=0.5106, median=0.5924, p75=0.6957, max=4.6026
  be_hit      : min=0.4881, p25=0.6042, median=0.6370, p75=0.6783, max=2.2410
--- OPEN_HOUR (n=614) ---
  stop_bps    : min=11.7968, p25=31.5262, median=36.0209, p75=42.3956, max=77.7322
  stat_bps    : min=9.8403, p25=9.8614, median=9.8934, p75=9.9319, max=10.9806
  slip_bps    : min=5.1630, p25=7.7399, median=9.7062, p75=12.4593, max=62.8104
  tot_cost_bps: min=15.0787, p25=17.6253, median=19.6103, p75=22.3985, max=72.7221
  cost_in_r   : min=0.2203, p25=0.4679, median=0.5505, p75=0.6637, max=1.7313
  be_hit      : min=0.4881, p25=0.5872, median=0.6202, p75=0.6655, max=1.0925
--- REST_OF_DAY (n=5997) ---
  stop_bps    : min=3.6358, p25=26.5431, median=31.7823, p75=37.5325, max=77.9160
  stat_bps    : min=9.8401, p25=9.8623, median=9.8961, p75=9.9377, max=10.9244
  slip_bps    : min=4.0080, p25=7.3536, median=8.5829, p75=10.3733, max=34.7817
  tot_cost_bps: min=13.8796, p25=17.2662, median=18.5057, p75=20.2948, max=44.7449
  cost_in_r   : min=0.2508, p25=0.5147, median=0.5954, p75=0.6987, max=4.6026
  be_hit      : min=0.5003, p25=0.6059, median=0.6382, p75=0.6795, max=2.2410
--- BY SYMBOL (medians) ---
  AXISBANK   (n= 765): stop_bps=34.41, stat_bps=9.89, slip_bps=8.80, cost_in_r=0.5559, be_hit=0.6223
  BHARTIARTL (n= 601): stop_bps=31.79, stat_bps=9.92, slip_bps=8.83, cost_in_r=0.6074, be_hit=0.6430
  HDFCBANK   (n= 494): stop_bps=31.53, stat_bps=9.87, slip_bps=8.54, cost_in_r=0.6052, be_hit=0.6421
  ICICIBANK  (n= 492): stop_bps=29.28, stat_bps=9.90, slip_bps=8.25, cost_in_r=0.6308, be_hit=0.6523
  INFY       (n= 807): stop_bps=33.79, stat_bps=9.90, slip_bps=8.76, cost_in_r=0.5627, be_hit=0.6251
  ITC        (n= 436): stop_bps=31.97, stat_bps=9.85, slip_bps=8.69, cost_in_r=0.5955, be_hit=0.6382
  LT         (n= 779): stop_bps=31.89, stat_bps=10.01, slip_bps=8.80, cost_in_r=0.5951, be_hit=0.6380
  RELIANCE   (n= 600): stop_bps=29.90, stat_bps=9.90, slip_bps=8.33, cost_in_r=0.6335, be_hit=0.6534
  SBIN       (n= 839): stop_bps=32.82, stat_bps=9.88, slip_bps=8.86, cost_in_r=0.5786, be_hit=0.6314
  TCS        (n= 798): stop_bps=32.64, stat_bps=9.96, slip_bps=8.54, cost_in_r=0.5896, be_hit=0.6358
```

---

## Task 4 & 5: Entry Price Definition, `structure_atr_v1.1`, & Label Distributions

- **Entry price definition:**
  - `trading/signals/candidate.py` (`structure_atr_v1.0`, `entry_method="DECISION_CLOSE"`): `entry_price = row["close"]` (decision bar `t` close). `stop_price` uses `max(structural_stop, entry_price - 1.5*atr_14)` for LONG (min/+ for SHORT).
  - `ml/labeling/engine.py` (`label_candidate`): `target_price = entry_price +- 1.5 * abs(entry_price - stop_price)`; scans `timestamp > candidate.timestamp` for `horizon_bars=12`.
  - **Opt-in `structure_atr_v1.1` (`CandidateConfig.v1_1()`, `entry_method="NEXT_BAR_OPEN"`):** `entry_price = next_bar_row["open"]`, `entry_timestamp = next_bar_row["timestamp"]`, `stop_price` is recomputed from `next_bar_row["open"]` using decision-bar `atr_14` and structural stop, and `label_candidate` scans `timestamp > candidate.entry_timestamp` (strictly after the entry bar).
  - **Tests (`tests/backtesting/test_candidate_and_labeling_v1_1.py`):** Verified `v1.0` byte-identical regression, `v1.1` barrier-start exclusion of `t+1`, and causality against `t+1` `high`/`low`/`close` perturbations (`tests/backtesting/`: **136 passed in 11.41s**).

### Label Distributions (`v1.0` vs `v1.1`, 2022–2026 OOS Folds)
```text
Fold 1 (n=1670): v1.0={'NO_EDGE': 1261, 'SHORT_SUCCESS': 156, 'LONG_SUCCESS': 253} | v1.1={'NO_EDGE': 1248, 'SHORT_SUCCESS': 161, 'LONG_SUCCESS': 261}
Fold 2 (n=677):  v1.0={'LONG_SUCCESS': 101, 'NO_EDGE': 520, 'SHORT_SUCCESS': 56}  | v1.1={'LONG_SUCCESS': 101, 'NO_EDGE': 515, 'SHORT_SUCCESS': 61}
Fold 3 (n=835):  v1.0={'LONG_SUCCESS': 98, 'NO_EDGE': 667, 'SHORT_SUCCESS': 70}   | v1.1={'LONG_SUCCESS': 103, 'NO_EDGE': 657, 'SHORT_SUCCESS': 75}
Fold 4 (n=2038): v1.0={'LONG_SUCCESS': 330, 'NO_EDGE': 1479, 'SHORT_SUCCESS': 229}| v1.1={'LONG_SUCCESS': 333, 'NO_EDGE': 1464, 'SHORT_SUCCESS': 241}
Fold 5 (n=1391): v1.0={'NO_EDGE': 1020, 'LONG_SUCCESS': 212, 'SHORT_SUCCESS': 159}| v1.1={'NO_EDGE': 1010, 'LONG_SUCCESS': 215, 'SHORT_SUCCESS': 166}

OVERALL (n=6611):
  LONG_SUCCESS  : v1.0= 994 (0.1504) | v1.1=1013 (0.1532)
  SHORT_SUCCESS : v1.0= 670 (0.1013) | v1.1= 704 (0.1065)
  NO_EDGE       : v1.0=4947 (0.7483) | v1.1=4894 (0.7403)
```

---

## Task 7: Manual-Delay Event Study (`OPEN` of `t+N`, `N = 1, 2, 3`)

Modeled median round-trip cost (statutory + slippage at `100k` / `75k` cap): **`18.58 bps`**

```text
N=1 ( 5m) OVERALL    : +3b: n=6611, mean=0.31, med=-0.74, hit=0.482, t=0.54 | +6b: n=6611, mean=0.18, med=-1.61, hit=0.474, t=0.21 | +12b: n=6611, mean=0.28, med=-2.82, hit=0.468, t=0.20
N=1 ( 5m) OPEN_HOUR  : +3b: n=614,  mean=2.12, med=1.38,  hit=0.521, t=1.16 | +6b: n=614,  mean=2.54, med=0.50,  hit=0.505, t=1.10 | +12b: n=614,  mean=1.11, med=0.00,  hit=0.493, t=0.35
N=1 ( 5m) REST_OF_DAY: +3b: n=5997, mean=0.12, med=-0.97, hit=0.478, t=0.20 | +6b: n=5997, mean=-0.06,med=-1.85, hit=0.471, t=-0.07| +12b: n=5997, mean=0.19, med=-3.12, hit=0.465, t=0.13
N=2 (10m) OVERALL    : +3b: n=6496, mean=0.18, med=-0.33, hit=0.487, t=0.33 | +6b: n=6496, mean=0.27, med=-1.29, hit=0.475, t=0.30 | +12b: n=6496, mean=0.38, med=-2.83, hit=0.467, t=0.26
N=2 (10m) OPEN_HOUR  : +3b: n=614,  mean=2.00, med=1.18,  hit=0.515, t=1.15 | +6b: n=614,  mean=1.45, med=0.00,  hit=0.495, t=0.64 | +12b: n=614,  mean=0.62, med=0.00,  hit=0.497, t=0.19
N=2 (10m) REST_OF_DAY: +3b: n=5882, mean=-0.01,med=-0.55, hit=0.484, t=-0.01| +6b: n=5882, mean=0.14, med=-1.35, hit=0.473, t=0.15 | +12b: n=5882, mean=0.35, med=-3.18, hit=0.464, t=0.23
N=3 (15m) OVERALL    : +3b: n=6377, mean=0.37, med=0.00,  hit=0.485, t=0.65 | +6b: n=6377, mean=0.60, med=-0.91, hit=0.481, t=0.65 | +12b: n=6377, mean=0.49, med=-2.49, hit=0.472, t=0.34
N=3 (15m) OPEN_HOUR  : +3b: n=614,  mean=1.51, med=0.00,  hit=0.495, t=0.90 | +6b: n=614,  mean=1.14, med=0.00,  hit=0.493, t=0.52 | +12b: n=614,  mean=0.92, med=-0.15, hit=0.497, t=0.28
N=3 (15m) REST_OF_DAY: +3b: n=5763, mean=0.25, med=0.00,  hit=0.484, t=0.41 | +6b: n=5763, mean=0.54, med=-1.00, hit=0.480, t=0.55 | +12b: n=5763, mean=0.45, med=-2.75, hit=0.469, t=0.29
```

---

## Task 8: Limit-Order Fill Study (`limit = close_t`, Valid 2 Bars, Net of Statutory Costs)

```text
N=1 STRICT: fill_rate=0.9688 (6405/6611) | FILLED net_stat_6b=-10.46 bps | MISSED net_stat_6b=14.16 bps
N=1 TOUCH : fill_rate=0.9941 (6572/6611) | FILLED net_stat_6b=-9.84 bps  | MISSED net_stat_6b=18.93 bps
N=2 STRICT: fill_rate=0.8122 (5276/6496) | FILLED net_stat_6b=-16.40 bps | MISSED net_stat_6b=2.08 bps
N=2 TOUCH : fill_rate=0.8265 (5369/6496) | FILLED net_stat_6b=-16.02 bps | MISSED net_stat_6b=2.24 bps
N=3 STRICT: fill_rate=0.7533 (4804/6377) | FILLED net_stat_6b=-19.75 bps | MISSED net_stat_6b=-0.17 bps
N=3 TOUCH : fill_rate=0.7656 (4882/6377) | FILLED net_stat_6b=-19.30 bps | MISSED net_stat_6b=-0.21 bps
```

---

## Task 9: Recommendation Executability Audit (`100k` Capital, `75k` Cap)

```text
Total pre-risk signals: 6611
Signals with clamped_qty >= 1 share: 6611 / 6611 (1.0000)
  qty_raw         : min=20.00, p25=74.00, median=114.00, p75=161.00, max=1428.00
  notional_raw    : min=63466.20, p25=130573.10, median=154556.00, p75=184713.55, max=1224500.00
  notional_to_100k: min=0.63, p25=1.31, median=1.55, p75=1.85, max=12.24
  qty_clamped     : min=17.00, p25=37.00, median=55.00, p75=71.00, max=295.00
  planned_risk    : min=30.50, p25=199.61, median=238.70, p75=282.35, max=499.13
```

---

## Task 10: Manual Execution Recommendation Payload Schema (Design Only)

Mapping against existing `trading/recommendation/models.py::RecommendationRecord`:

| Required Field | Status in `RecommendationRecord` | Proposed Type & Semantics |
| --- | --- | --- |
| `side` | **EXISTS** (`recommended_direction`) | `RecommendationDirection` (`BUY` / `SELL` / `NO_TRADE`) |
| `entry_zone` | **EXISTS** (`entry_zone_low`, `entry_zone_high`) | `float` pair (acceptable entry price band in INR) |
| `limit_price` | **NEW** (`entry_price` exists as reference) | `float` (exact broker limit order price) |
| `stop` | **EXISTS** (`stop_loss_price`) | `float` (hard stop-loss price) |
| `target` | **EXISTS** (`target_1`, `target_2`, `target_3`) | `float` (primary 1.5R target + optional scale-out targets) |
| `clamped_quantity` | **NEW** (`suggested_quantity` exists) | `int` (`floor(min(raw_notional, 0.75 * equity) / limit_price)`) |
| `expiry_bars` | **NEW** (`expiry_time` exists as ISO str) | `int` (number of 5m bars before unexecuted limit order cancels, e.g. `2`) |
| `max_chase_price` | **NEW** | `float` (hard ceiling for BUY / floor for SELL beyond which user must not chase) |
| `exit_time_60m` | **NEW** | `str` (ISO IST timestamp = `min(decision_ts + 60m, 15:20 IST)`) |
| `remaining_daily_entries` | **NEW** | `int` (remaining entries allowed today under daily trade cap) |
| `remaining_daily_loss_budget_inr` | **NEW** | `float` (remaining INR loss budget before daily kill-switch) |

---

## Risks & Anything Still Unproven

1. **No Positive Edge Found Under Any Delay or Order Type:** Market orders after 5/10/15m human delay yield `~0 bps` gross (`<= +2.54 bps` vs `18.58 bps` cost), and passive limit orders at `close_t` suffer severe adverse selection (`-10.46` to `-19.75 bps`).
2. **100k Capital Cost Drag:** `₹20`/order flat brokerage (`₹47.20` RT incl. GST) pushes statutory costs alone to `~9.9–10.8 bps` on `₹70k–₹75k` positions (`~0.59R` total cost with slippage, `63.70%` breakeven hit rate).
3. **Unproven:** Whether an ML-filtered subset or higher-timeframe / wider-stop candidate policy (`stop_bps >= 80–100 bps`) achieves positive expectancy net of `18.58 bps` friction.
