# Edge Gate Cost Sensitivity Report (Phase 1 — Navia Cost Profile)

> **COST-SENSITIVITY CHECK ONLY:** No strategy re-tuning, no signal re-selection, and no new parameters were introduced. Evaluated on the frozen Phase-8 baseline (`BaselineStrategy_v1.0` / `structure_atr_v1.1`, `DELAY_N_BARS=2`, 5 folds, `advisory_clamped_v1`) against `strategy_ready_5m_20220101_20261208.parquet`.

- **Generated (UTC):** 2026-12-22T18:36:30.790678+00:00
- **Primary Broker Profile:** `navia_intraday_equity` (Rs 0 brokerage; ~3.5445 bps statutory round trip, `gst_on_ipft=false` pending contract notes)
- **Slippage Fallback Notice:** Fewer than 5 live depth-recorded sessions exist, so scenarios use conservative fallback tiers + explicit legacy 18–30 bps comparisons.

## Section 1 — Risk-Gated `EdgeGate` Run (RISK-GATED & STATISTICALLY INSUFFICIENT: n = 10 OOS Entries)

> **STATISTICALLY INSUFFICIENT (`n = 10 < 300`):** This table reproduces the unmodified `EdgeGate` (`HistoricalBacktestEngine`) pipeline under `advisory_clamped_v1`. Treat the net bps here as informational only — see root-cause funnel explanation below and **Section 2** for the full `6,611`-signal pre-risk sensitivity test.

### Why `EdgeGate` Collapsed from 6,683 Strategy Signals to 10 OOS Entries

1. **Not fold selection:** All 5 walk-forward OOS folds (`folds=5`, `train_ratio=0.60`, `purge_minutes=60`, `2024-12-18` to `2026-12-08`, `364,536` rows) executed cleanly, generating **`6,683` strategy signals** (`Fold 1: 1,690`, `Fold 2: 686`, `Fold 3: 852`, `Fold 4: 2,063`, `Fold 5: 1,392`), matching the **`6,611` pre-risk valid candidates** in `RESEARCH_CONCLUSION_20261220.md` after skipping `72` end-of-day / invalid-stop signals.
2. **Risk Engine `MAX_GROSS_EXPOSURE = 0.75` veto:** Under `RISK-v1.0` (`risk_per_trade = 0.005` = ₹500 on ₹100k equity), raw stop sizing (`floor(500 / stop_dist)`) with tight 5-min NSE stops (`median 32.2 bps`) yields a median notional of `~₹155k` (`1.55x` equity), exceeding the `0.75` (`₹75,000`) cap. `RiskEngine` therefore rejected **`6,668` signals** with `RiskReasonCode.MAX_GROSS_EXPOSURE` (`reason = "Maximum gross exposure would be exceeded."`) and **`4` signals** with `RiskReasonCode.DUPLICATE_SYMBOL`.
3. **`advisory_clamped_v1` string-match bug in `backtesting/engine.py` (line 366):** Although `EdgeGate` enables `sizing_policy="advisory_clamped_v1"` to clamp notionals down to ₹75,000, `backtesting/engine.py:366` checks the prose `risk.reason` string instead of `risk.reason_code.value` against an out-of-sync tuple (`"MAX_GROSS_EXPOSURE_EXCEEDED"`, `"GROSS_EXPOSURE_LIMIT"`, etc.) that matches neither `"Maximum gross exposure would be exceeded."` nor `RiskReasonCode.MAX_GROSS_EXPOSURE`. Thus clamping did NOT fire (`non_cap_block = True`), leaving **only the `11` unusually wide-stop signals** (`stop_bps >= 66.7 bps`, where unclamped notional happened to be `<= ₹75k`), which produced **`10` unique `(symbol, entry_time)` entries** (`1` canceled pre-EOD pending fill; `11` closed exit legs due to a `50%` partial TP on `SBIN 2026-02-02`; Fold counts: `4 + 0 + 4 + 2 + 0 = 10`).

| Scenario | Slip/Leg (bps) | Explicit RT (bps) | Break-Even (bps) | Trades | Gross (bps) [95% CI] | Net (bps) [95% CI] | Req Slip/Leg (Net=0) | Gross PnL (INR) | Fees (INR) | Slippage (INR) | Net PnL (INR) | Pos Fold Frac | Verdict |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: | --- |
| `navia_slippage_low` | 4.00 | 3.54 | **11.54** | 10 (risk-gated) | +7.84 [-27.34, +46.83] | -3.68 [-38.86, +35.29] | 2.15 bps/leg | 533.62 | 240.73 | 543.47 | -250.58 | 0.40 | `REJECTED` |
| `navia_slippage_medium` | 8.00 | 3.54 | **19.54** | 10 (risk-gated) | +7.84 [-27.34, +46.82] | -11.67 [-46.83, +27.30] | 2.15 bps/leg | 533.62 | 240.66 | 1086.95 | -793.98 | 0.40 | `REJECTED` |
| `navia_slippage_high` | 18.00 | 3.54 | **39.54** | 10 (risk-gated) | +7.84 [-27.32, +46.80] | -31.64 [-66.75, +7.31] | 2.15 bps/leg | 533.62 | 240.57 | 2445.63 | -2152.58 | 0.40 | `REJECTED` |
| `old_assumption_18bps_rt` | 5.00 | 8.00 | **18.00** | 10 (risk-gated) | +7.84 [-27.34, +46.83] | -10.13 [-45.30, +28.84] | undefined (gross < statutory) | 533.62 | 543.47 | 679.34 | -689.19 | 0.40 | `REJECTED` |
| `old_assumption_30bps_rt` | 10.00 | 10.00 | **30.00** | 10 (risk-gated) | +7.84 [-27.33, +46.81] | -22.11 [-57.26, +16.86] | undefined (gross < statutory) | 533.62 | 679.34 | 1358.68 | -1504.40 | 0.40 | `REJECTED` |

### Section 1 Scenario Notes & Required Slippage

- **`navia_slippage_low`** (Navia Rs 0 brokerage + conservative high-liquidity fallback slippage (1L tier) — source: `CONSERVATIVE_FALLBACK_LIQUIDITY_TIER`): `required slippage per leg for net = 0`: **2.15 bps/leg** (effective statutory RT=3.54 bps) | Verdict `REJECTED` — Rejected (never reached CANDIDATE): net_expectancy=-25.06 <= 0.0; entries=10 < 300; ci_lower=-265.50 <= 0; positive_fold_fraction=0.40 < 0.60; null_status=INSUFFICIENT_SAMPLE
- **`navia_slippage_medium`** (Navia Rs 0 brokerage + conservative medium-liquidity fallback slippage (1L tier) — source: `CONSERVATIVE_FALLBACK_LIQUIDITY_TIER`): `required slippage per leg for net = 0`: **2.15 bps/leg** (effective statutory RT=3.54 bps) | Verdict `REJECTED` — Rejected (never reached CANDIDATE): net_expectancy=-79.40 <= 0.0; entries=10 < 300; ci_lower=-320.52 <= 0; positive_fold_fraction=0.40 < 0.60; null_status=INSUFFICIENT_SAMPLE
- **`navia_slippage_high`** (Navia Rs 0 brokerage + conservative low-liquidity fallback slippage (1L tier) — source: `CONSERVATIVE_FALLBACK_LIQUIDITY_TIER`): `required slippage per leg for net = 0`: **2.15 bps/leg** (effective statutory RT=3.54 bps) | Verdict `REJECTED` — Rejected (never reached CANDIDATE): net_expectancy=-215.26 <= 0.0; entries=10 < 300; ci_lower=-456.92 <= 0; positive_fold_fraction=0.40 < 0.60; null_status=INSUFFICIENT_SAMPLE
- **`old_assumption_18bps_rt`** (Legacy 18 bps round-trip assumption (8 bps fees + 5 bps/leg slippage) — source: `LEGACY_18_BPS_RT_ASSUMPTION`): `required slippage per leg for net = 0`: **undefined (gross < statutory)** (effective statutory RT=7.99 bps) | Verdict `REJECTED` — Rejected (never reached CANDIDATE): net_expectancy=-68.92 <= 0.0; entries=10 < 300; ci_lower=-309.93 <= 0; positive_fold_fraction=0.40 < 0.60; null_status=INSUFFICIENT_SAMPLE
- **`old_assumption_30bps_rt`** (Legacy 30 bps round-trip assumption (10 bps fees + 10 bps/leg slippage) — source: `LEGACY_30_BPS_RT_ASSUMPTION`): `required slippage per leg for net = 0`: **undefined (gross < statutory)** (effective statutory RT=9.99 bps) | Verdict `REJECTED` — Rejected (never reached CANDIDATE): net_expectancy=-150.44 <= 0.0; entries=10 < 300; ci_lower=-391.89 <= 0; positive_fold_fraction=0.40 < 0.60; null_status=INSUFFICIENT_SAMPLE

---

## Section 2 — Full Pre-Risk OOS Signal Set (`6,611` Signals -> `6,377` `N=2` Trades, 2022–2026)

> **UNFILTERED PRE-RISK BENCHMARK:** Evaluates all **`6,611` pre-risk OOS signals** across the exact 5 walk-forward folds (`RESEARCH_CONCLUSION_20261220.md` signal set: `BaselineStrategy_v1.0` + `structure_atr_v1.1`). Each signal enters independently at `DELAY_N_BARS=2` (`t+2` open; `234` late-session signals in the last 10m with `t+2` at/after closing bar cannot enter, yielding **`6,377` executable trades** across **`462` IST trading days**), sized under `advisory_clamped_v1` (₹75,000 cap on ₹100,000 equity) and managed by exact `HistoricalBacktestEngine` exit semantics (`structure_atr_v1.1` stop, `1.5R` 50%-partial + trailing breakeven, `60m` max hold, EOD exit). 95% confidence intervals use day-clustered bootstrap (`1,000` replicates, `seed=42`).

| Scenario | Slip/Leg (bps) | Explicit RT (bps) | Break-Even (bps) | Signals | Trades (N=2) | Gross (bps) [95% CI] | Net (bps) [95% CI] | Req Slip/Leg (Net=0) | Gross PnL (INR) | Fees (INR) | Slippage (INR) | Net PnL (INR) | Pos Fold Frac | Verdict |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: | --- |
| `navia_slippage_low` | 4.00 | 3.54 | **11.54** | 6,611 | 6,377 | +0.28 [-1.65, +2.08] | -11.27 [-13.19, -9.47] | undefined (gross < statutory) | 13112.80 | 167441.61 | 378155.71 | -532484.52 | 0.00 | `REJECTED` |
| `navia_slippage_medium` | 8.00 | 3.54 | **19.54** | 6,611 | 6,377 | +0.28 [-1.65, +2.08] | -19.27 [-21.19, -17.47] | undefined (gross < statutory) | 13112.80 | 167404.42 | 756311.42 | -910603.03 | 0.00 | `REJECTED` |
| `navia_slippage_high` | 18.00 | 3.54 | **39.54** | 6,611 | 6,377 | +0.28 [-1.65, +2.08] | -39.26 [-41.19, -37.47] | undefined (gross < statutory) | 13112.80 | 167308.39 | 1701700.69 | -1855896.28 | 0.00 | `REJECTED` |
| `old_assumption_18bps_rt` | 5.00 | 8.00 | **18.00** | 6,611 | 6,377 | +0.28 [-1.65, +2.08] | -17.72 [-19.65, -15.92] | undefined (gross < statutory) | 13112.80 | 378155.71 | 472694.64 | -837737.54 | 0.00 | `REJECTED` |
| `old_assumption_30bps_rt` | 10.00 | 10.00 | **30.00** | 6,611 | 6,377 | +0.28 [-1.65, +2.08] | -29.72 [-31.65, -27.93] | undefined (gross < statutory) | 13112.80 | 472694.63 | 945389.27 | -1404971.10 | 0.00 | `REJECTED` |

### Section 2 Pre-Risk Scenario Summary & Required Slippage

- **`navia_slippage_low`** (Navia Rs 0 brokerage + conservative high-liquidity fallback slippage (1L tier) — source: `CONSERVATIVE_FALLBACK_LIQUIDITY_TIER`): gross `+0.28 bps` (`[-1.65, +2.08]`), net `-11.27 bps` (`[-13.19, -9.47]`), `required slippage per leg for net = 0`: **undefined (gross < statutory)** | Verdict `REJECTED`
- **`navia_slippage_medium`** (Navia Rs 0 brokerage + conservative medium-liquidity fallback slippage (1L tier) — source: `CONSERVATIVE_FALLBACK_LIQUIDITY_TIER`): gross `+0.28 bps` (`[-1.65, +2.08]`), net `-19.27 bps` (`[-21.19, -17.47]`), `required slippage per leg for net = 0`: **undefined (gross < statutory)** | Verdict `REJECTED`
- **`navia_slippage_high`** (Navia Rs 0 brokerage + conservative low-liquidity fallback slippage (1L tier) — source: `CONSERVATIVE_FALLBACK_LIQUIDITY_TIER`): gross `+0.28 bps` (`[-1.65, +2.08]`), net `-39.26 bps` (`[-41.19, -37.47]`), `required slippage per leg for net = 0`: **undefined (gross < statutory)** | Verdict `REJECTED`
- **`old_assumption_18bps_rt`** (Legacy 18 bps round-trip assumption (8 bps fees + 5 bps/leg slippage) — source: `LEGACY_18_BPS_RT_ASSUMPTION`): gross `+0.28 bps` (`[-1.65, +2.08]`), net `-17.72 bps` (`[-19.65, -15.92]`), `required slippage per leg for net = 0`: **undefined (gross < statutory)** | Verdict `REJECTED`
- **`old_assumption_30bps_rt`** (Legacy 30 bps round-trip assumption (10 bps fees + 10 bps/leg slippage) — source: `LEGACY_30_BPS_RT_ASSUMPTION`): gross `+0.28 bps` (`[-1.65, +2.08]`), net `-29.72 bps` (`[-31.65, -27.93]`), `required slippage per leg for net = 0`: **undefined (gross < statutory)** | Verdict `REJECTED`
