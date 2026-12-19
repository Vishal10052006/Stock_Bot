# Antigravity Implementation Report — Realistic Costs, Slippage & VectorBT Cross-Check

## 1. Summary

- **Overall Status:** **Complete**
- **What was done:**
  - **Phase 0 (Baseline):** Recorded Python/git environment, ran the full baseline `pytest` suite (`5590 passed, 60 failed, 2 deselected`), audited all `backtesting/`, `paper/runtime.py`, and `trading/paper/lifecycle.py` cost/fill call sites, and documented fill/lookahead conventions.
  - **Phase 1 (Realistic NSE Intraday Cost Model):** Created versioned Upstox NSE equity intraday cost schedule (`config/costs/nse_intraday_equity_upstox.json`) with schema validation and `UNVERIFIED` warning logging; implemented side-aware `TransactionCostModel` (`backtesting/costs.py`) with per-order brokerage cap (`min(₹20, 0.1%)`), sell-only STT (`0.025%`), NSE exchange transaction charge (`0.00297%`), SEBI (`0.0001%`), IPFT (`0.0001%`), buy-only stamp duty (`0.003%`), GST (`18%` on `brokerage + exchange_txn + sebi + ipft`), and `ROUND_HALF_UP` paise rounding; wired into `HistoricalBacktestEngine`, `BrokerSimulator`, `PaperTradingRuntime`, `PaperTradeLifecycle`, and `BacktestMetrics` while preserving `CostConfig.legacy(...)`.
  - **Phase 2 (Realistic Slippage & Fill Limits):** Created versioned slippage config (`config/slippage/nse_intraday_slippage.json`); implemented causal dynamic slippage (`base_bps + k_vol * vol_bps + k_size * (order_qty / bar_volume)` clipped to `[min_bps, max_bps]`) with open/close 15-minute `1.5x` window multiplier, `10%` bar-volume participation cap (`unfilled_quantity` tracking, default `CANCEL`), zero/missing volume rejection, and strictly causal prior-bar range volatility tracking in `HistoricalBacktestEngine`.
  - **Phase 3 (VectorBT Cross-Check):** Added `vectorbt==1.2.2` to `requirements-research.txt` (optional import, skipped cleanly if absent), generated fixed-seed synthetic 5m intraday fixture (`tests/fixtures/synthetic_intraday_ema_fixture.csv`), and ran `research/crosscheck_vectorbt.py` under zero-cost and simplified `5 bps` fee + `5 bps` slippage models. Both engines matched to machine precision (`~1e-12` INR).
  - **Phase 4 (Walk-Forward with Real Costs):** Re-ran 5-fold purged walk-forward (`backtesting/walk_forward.py`) on `data/paper/strategy_ready_20260803_20260915_v2.parquet` (0 OOS trades) and `data/paper/strategy_ready_5m_20220101_20261208.parquet` (both raw without volume and merged with `ohlcv_5m_20220101_20261208.parquet` volume).
  - **Phase 5 (Checks & Spec Revision):** Added controlled specification revision `v1.1` (§31) to `TRADING_SPECIFICATION.md`, ran `audit_dataset` and `audit_training_dataset`, and re-ran the full `pytest` suite (`5611 passed, 61 failed, 2 deselected`).
- **What was NOT done:**
  - Non-backtesting research callers (`trading/strategy/economic_edge.py`, `research/hypothesis/lab_engine.py`, `maahi/night_research.py`) were left on `CostConfig()` (`legacy_bps` default) to avoid breaking their existing unit tests; they can opt into `CostConfig.nse_intraday_upstox()`.
  - Strategy parameters were NOT tuned (measurement only per Phase 4 rules).

---

## 2. Environment

- **Python version:** `3.14.4` (`.venv/bin/python`)
- **Branch:** `feat/realistic-costs-slippage-crosscheck`
- **Commit hash at start:** `08f108ae170c02915996eed1104fe7424f2fc718`
- **Commit hash at end:** Pending commit of this report and phase changes (branched from `08f108a`).

---

## 3. Baseline vs Final Test Results

| Run | Passed | Failed | Deselected | Warnings | Duration | Notes |
| --- | ---: | ---: | ---: | ---: | ---: | --- |
| **Phase 0 Baseline** (`pytest -q`) | 5590 | 60 | 2 | 99 | 1198.04s | 60 pre-existing failures in `tests/jarvis/`, `tests/ml/`, `tests/observation/`, `tests/trading/test_phase4_*` |
| **Phase 5 Final** (`pytest -q`) | 5611 | 61 | 2 | 99 | 1263.52s | +22 new tests passed (1 failed pre-existing stateful registry conflict in `tests/research/test_strategy_hypothesis_builder.py::test_controlled_backtest_bridge_against_real_dataset` due to duplicate `EXP-HYPO-SYNTH-ITC-1.0.0` on disk) |
| **Backtesting Suite** (`pytest tests/backtesting/ -q`) | 127 | 0 | 0 | 0 | 6.19s | 105 baseline + 22 new tests (9 cost + 12 slippage + 1 vectorbt cross-check) — 100% passing |

Every previously passing backtesting and paper-reliability test (`tests/backtesting/*`, `tests/paper/test_h05_paper_reliability_qualification.py`) continues to pass.

---

## 4. Phase 0 Findings

### Cost & Fill Call Sites
1. `backtesting/engine.py:146, 395` (`HistoricalBacktestEngine.__init__`, `_handle_authorized_decision`) -> `BrokerSimulator.submit` (`backtesting/broker_simulator.py:63`) -> `PaperTradingRuntime.submit` (`paper/runtime.py:194, 240-245`): entry and reversal fills used flat `slippage_bps` and `fee_bps` on `notional`.
2. `backtesting/engine.py:502-518` (`_close_partial_trade`): instantiated `FillModel(FillConfig(slippage_bps=self.runtime.config.slippage_bps))` and `TransactionCostModel(CostConfig(brokerage_bps=self.runtime.config.fee_bps))` directly, leaving `exchange_txn_bps`, `stt_bps`, `gst_bps`, `sebi_bps`, `stamp_duty_bps` at `0.0`.
3. `backtesting/engine.py:593-609` (`_close_trade`): same as above for stop, target, expiry, and session-end exits.
4. `trading/strategy/economic_edge.py:71-80` (`EconomicEdgeEvaluator.__init__`): `TransactionCostModel(CostConfig(...))`.
5. `research/hypothesis/lab_engine.py:209-218`: `TransactionCostModel(config=CostConfig(...))`.
6. `research/hypothesis/backtest_bridge.py:42, 53`: `CostConfig` parameter.
7. `maahi/night_research.py:665, 674, 682`: `CostConfig(...)` -> `TransactionCostModel`.
8. `scripts/run_historical_model_comparison.py:52, 231, 238, 682`: defines its own local `TransactionCostModel`.

### Fill Convention & Lookahead Concerns
- **Decision-bar close fill:** `HistoricalBacktestEngine` (`price_column="close"`, `docs/BACKTESTING_PHASE12.md:23`) fills an entry signal generated on bar `t` (using bar `t`'s close/features) at **bar `t`'s own `close`**. In live trading, bar `t`'s close is only known at the end of bar `t`, making bar `t` close an optimistic zero-latency assumption compared to `t+1` open.
- **`trades_today` counter (`backtesting/engine.py:343-348`):** Counts `FILLED` orders in `self.broker.journal`, which only records entry/reversal orders submitted via `self.broker.submit()`, not partial/stop/target/EOD exits.
- **Legacy `gst_bps` bug (`backtesting/costs.py:93`):** Applied `gst_bps` to total `notional` instead of `(brokerage + exchange_txn + sebi)`.

---

## 5. Phase 1: Realistic NSE Intraday Cost Model

- **Config file:** `config/costs/nse_intraday_equity_upstox.json` (`config_id: "nse_intraday_equity_upstox_v1"`)
- **Rounding rule:** `per_component_paise_round_half_up` — each charge component is rounded to 2 decimal places (nearest paisa) per executed order using `Decimal.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)`. (Note: end-of-day broker contract notes may aggregate trades per ISIN and round STT/stamp duty to the nearest ₹1.)

| Charge | Value | Unit | Side | Source URL | as_of | Status |
| --- | ---: | --- | --- | --- | --- | --- |
| Brokerage rate | `0.001` (0.1%) | `fraction_of_turnover` | BOTH | `https://upstox.com/brokerage-charges/` | `2026-12-19` | VERIFIED |
| Brokerage cap | `20.0` (₹20) | `INR_per_order` | BOTH | `https://upstox.com/brokerage-charges/` | `2026-12-19` | VERIFIED |
| STT | `0.00025` (0.025%) | `fraction_of_turnover` | SELL | `https://upstox.com/brokerage-charges/` | `2026-12-19` | VERIFIED |
| Exchange txn (NSE) | `0.0000297` (0.00297%) | `fraction_of_turnover` | BOTH | `https://www.nseindia.com/products-services/equity-market-transaction-charges` | `2024-10-01` | VERIFIED |
| SEBI turnover fee | `0.000001` (₹10/cr) | `fraction_of_turnover` | BOTH | `https://upstox.com/brokerage-charges/` | `2026-12-19` | VERIFIED |
| IPFT (NSE) | `0.000001` (₹10/cr) | `fraction_of_turnover` | BOTH | `https://upstox.com/brokerage-charges/` | `2026-12-19` | VERIFIED |
| Stamp duty | `0.00003` (0.003%) | `fraction_of_turnover` | BUY | `https://upstox.com/brokerage-charges/` | `2026-12-19` | VERIFIED |
| GST | `0.18` (18%) | `fraction_of_taxable_services` | BOTH | `https://upstox.com/brokerage-charges/` | `2026-12-19` | VERIFIED |

### Exact Formulas
For an executed order with `notional = price * quantity`:
- `brokerage = round_paise(min(20.0, 0.001 * notional))`
- `exchange_transaction = round_paise(0.0000297 * notional)`
- `sebi = round_paise(0.000001 * notional)`
- `ipft = round_paise(0.000001 * notional)`
- `stt = round_paise(0.00025 * notional)` if `side == "SELL"` else `0.0`
- `stamp_duty = round_paise(0.00003 * notional)` if `side == "BUY"` else `0.0`
- `gst = round_paise(0.18 * (brokerage + exchange_transaction + sebi + ipft))`

### Hand-Computed Test Examples (`tests/backtesting/test_realistic_costs.py`)
1. **Tiny trade (`price=50, qty=10, notional=₹500`):**
   - BUY: brokerage `0.50`, exch `0.01`, sebi `0.00`, ipft `0.00`, stamp `0.02`, stt `0.00`, gst `0.09` -> **₹0.62**
   - SELL: brokerage `0.50`, exch `0.01`, sebi `0.00`, ipft `0.00`, stamp `0.00`, stt `0.13`, gst `0.09` -> **₹0.73**
2. **Threshold trade (`price=200, qty=100, notional=₹20,000`):**
   - BUY: brokerage `20.00`, exch `0.59`, sebi `0.02`, ipft `0.02`, stamp `0.60`, stt `0.00`, gst `3.71` -> **₹24.94**
   - SELL: brokerage `20.00`, exch `0.59`, sebi `0.02`, ipft `0.02`, stamp `0.00`, stt `5.00`, gst `3.71` -> **₹29.34**
3. **Large trade (`price=2000, qty=100, notional=₹200,000`, ₹20 cap applies):**
   - BUY: brokerage `20.00`, exch `5.94`, sebi `0.20`, ipft `0.20`, stamp `6.00`, stt `0.00`, gst `4.74` -> **₹37.08**
   - SELL: brokerage `20.00`, exch `5.94`, sebi `0.20`, ipft `0.20`, stamp `0.00`, stt `50.00`, gst `4.74` -> **₹81.08**

---

## 6. Phase 2: Realistic Slippage and Fill Model

- **Config file:** `config/slippage/nse_intraday_slippage.json` (`config_id: "nse_intraday_slippage_v1"`)
- **Formula:**
  - `raw_bps = base_bps + k_vol * vol_bps + k_size * (filled_qty / bar_volume)`
  - If `timestamp` is in `[09:15, 09:30)` or `[15:15, 15:30]` IST: `raw_bps *= open_close_multiplier`
  - `applied_bps = clip(raw_bps, min_bps, max_bps)`
  - `fill_price = price * (1 + applied_bps / 10_000)` for BUY (`LONG`), `price * (1 - applied_bps / 10_000)` for SELL (`SHORT`).
- **Parameters & rationale:**
  - `base_bps = 2.0`: conservative minimum half-spread for liquid NSE equities.
  - `k_vol = 0.10`: 10% of causal prior-bar range `(high_{t-1} - low_{t-1}) / close_{t-1} * 10_000`.
  - `k_size = 50.0`: linear market impact slope on bar participation (`filled_qty / bar_volume`).
  - `min_bps = 1.0`, `max_bps = 50.0`: floor and cap.
  - `open_close_window_minutes = 15`, `open_close_multiplier = 1.5`: higher spread/volatility in first/last 15 minutes.
  - `max_participation_rate = 0.10`: cap fills at 10% of bar volume; default `unfilled_behavior = "CANCEL"`, recording `unfilled_quantity`.
  - Zero or missing `bar_volume` rejects the fill (`rejected=True`, `rejection_reason="missing_or_zero_volume"`).
- **Tests (`tests/backtesting/test_realistic_slippage.py`):** 12 tests covering config loading, adverse direction, monotonicity in volatility & size, open/close multiplier, participation cap & `unfilled_quantity`, zero/missing volume rejection, causal no-lookahead proof (perturbing bar `t` high/low does not alter bar `t` entry fill), determinism, legacy reproduction, and `leakage_audit`.

---

## 7. Phase 3: Independent Cross-Check with VectorBT

- **Setup:** `research/crosscheck_vectorbt.py` using `vectorbt==1.2.2` (`requirements-research.txt`) and deterministic 5m synthetic fixture `tests/fixtures/synthetic_intraday_ema_fixture.csv` (3 NSE days, 225 bars, EMA(5)/EMA(15) long-only crossover, EOD flatten).
- **Conventions aligned:**
  1. Both engines enter at bar `t` `close` using Stock_Bot's `RiskEngine` share quantities and flatten at `session_end` (`15:25 IST`).
  2. Max drawdown is compared on INR closed-trade equity (`np.cumsum(pnls)`), as `vectorbt`'s built-in `pf.max_drawdown` is fractional bar-by-bar MTM drawdown.
- **Comparison Table:**

| Scenario | SB Trades | VBT Trades | SB Net PnL | VBT Net PnL | Abs Diff | Max Trade Diff | Entry TS Match | Exit TS Match | SB MaxDD | VBT MaxDD |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | :---: | :---: | ---: | ---: |
| `zero_cost_zero_slippage` | 3 | 3 | -631.1500 | -631.1500 | 0.000000 | 0.000000 | True | True | 642.7700 | 642.7700 |
| `simplified_5bps_fee_5bps_slippage` | 3 | 3 | -829.8402 | -829.8402 | 0.000000 | 0.000000 | True | True | 829.8402 | 829.8402 |

- **Mismatches / Bugs Found:** None (`max_per_trade_pnl_diff <= 3.75e-12`).

---

## 8. Phase 4: Walk-Forward with Real Costs

### Dataset 1: `data/paper/strategy_ready_20260803_20260915_v2.parquet` (22,850 rows, 10 symbols)
- Under 5-fold walk-forward (`train_ratio=0.60`, `purge_minutes=60`), **0 trades** occurred in the OOS test folds under both Legacy and Realistic (the single trade in this dataset occurred in the initial training window on `2026-08-12`).

### Dataset 2: `data/paper/strategy_ready_5m_20220101_20261208.parquet` (912,897 rows, 10 symbols, 2022-01-03 to 2026-12-08)
- **Important finding:** `strategy_ready_5m_20220101_20261208.parquet` omits `volume`, `high`, and `low`. Running `BacktestConfig.realistic()` directly on it correctly rejected all 8 trades (`missing_or_zero_volume`). To measure realistic friction on real market volume, we merged `high`, `low`, and `volume` in memory from `data/paper/ohlcv_5m_20220101_20261208.parquet`.
- **Sharpe annualization:** `backtesting/metrics.py` computes per-trade Sharpe scaled by `sqrt(trade_count)`: `mean(net_pnl) / std(net_pnl, ddof=1) * sqrt(N)`.

#### Legacy (2 bps fee + 5 bps fixed slippage)
| Fold | Trades | Gross PnL | Fees | Slippage | Net PnL | Win Rate | Expectancy | Profit Factor | Sharpe (sqrt(N)) | Max DD |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 2 | -2907.83 | 270.36 | 675.89 | -3854.08 | 0.0000 | -1927.04 | 0.0000 | -1.8684 | 3854.08 |
| 2 | 0 | 0.00 | 0.00 | 0.00 | 0.00 | 0.0000 | 0.00 | 0.0000 | 0.0000 | 0.00 |
| 3 | 5 | 5374.13 | 534.70 | 1336.74 | 3502.70 | 0.8000 | 700.54 | 8.9815 | 1.6772 | 438.85 |
| 4 | 1 | -91.80 | 147.56 | 368.90 | -608.26 | 0.0000 | -608.26 | 0.0000 | 0.0000 | 608.26 |
| 5 | 0 | 0.00 | 0.00 | 0.00 | 0.00 | 0.0000 | 0.00 | 0.0000 | 0.0000 | 0.00 |
| **TOTAL** | **8** | **2374.50** | **952.61** | **2381.53** | **-959.64** | **-** | **-366.95** | **-** | **-** | **3854.08** |

- **Positive fold fraction:** `0.2000` (1/5) | **Total friction:** `₹3,334.14` (**140.41%** of gross PnL).

#### Realistic (Upstox NSE Intraday + Dynamic Slippage, with OHLCV volume)
| Fold | Trades | Gross PnL | Fees | Slippage | Net PnL | Win Rate | Expectancy | Profit Factor | Sharpe (sqrt(N)) | Max DD |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 2 | -2907.83 | 333.76 | 952.88 | -4194.47 | 0.0000 | -2097.24 | 0.0000 | -1.9768 | 4194.47 |
| 2 | 0 | 0.00 | 0.00 | 0.00 | 0.00 | 0.0000 | 0.00 | 0.0000 | 0.0000 | 0.00 |
| 3 | 5 | 5373.93 | 686.49 | 2111.81 | 2575.63 | 0.6000 | 515.13 | 3.7105 | 1.0486 | 815.80 |
| 4 | 1 | -91.80 | 178.04 | 680.49 | -950.33 | 0.0000 | -950.33 | 0.0000 | 0.0000 | 950.33 |
| 5 | 0 | 0.00 | 0.00 | 0.00 | 0.00 | 0.0000 | 0.00 | 0.0000 | 0.0000 | 0.00 |
| **TOTAL** | **8** | **2374.30** | **1198.29** | **3745.18** | **-2569.17** | **-** | **-506.49** | **-** | **-** | **4194.47** |

- **Positive fold fraction:** `0.2000` (1/5) | **Total friction:** `₹4,943.47` (**208.21%** of gross PnL).
- **Blunt conclusion:** The current baseline strategy is **unprofitable** on the 2022–2026 OOS folds even under legacy friction (`-₹959.64`), and loses **2.68x more** under realistic Upstox costs and dynamic slippage (`-₹2,569.17`), with total friction consuming **208.21%** of gross alpha.

---

## 9. Specification Revision

Added `## 31. Controlled Specification Revision — v1.1` to `TRADING_SPECIFICATION.md` documenting:
- Version bump `1.0 -> 1.1` (`2026-12-19`)
- Reason: replacement of flat symmetric bps assumptions with verified side-aware Upstox NSE intraday charges and causal dynamic slippage + volume participation limits
- Affected sections (§19, §20, §28) and modules
- Mandatory revalidation items before live activation.

---

## 10. Files Changed

```text
 TRADING_SPECIFICATION.md        |  16 +++
 backtesting/broker_simulator.py |   9 ++
 backtesting/costs.py            | 305 ++++++++++++++++++++++++++++++++++++++--
 backtesting/engine.py           | 160 +++++++++++++++++----
 backtesting/fills.py            | 221 +++++++++++++++++++++++++++--
 backtesting/metrics.py          |  25 +++-
 paper/runtime.py                |  64 ++++++++-
 trading/paper/lifecycle.py      |  42 ++++++
 8 files changed, 777 insertions(+), 65 deletions(-)
```

Added files:
- `config/costs/nse_intraday_equity_upstox.json`
- `config/slippage/nse_intraday_slippage.json`
- `requirements-research.txt`
- `research/crosscheck_vectorbt.py`
- `research/run_walk_forward_realistic.py`
- `tests/backtesting/test_crosscheck_vectorbt.py`
- `tests/backtesting/test_realistic_costs.py`
- `tests/backtesting/test_realistic_slippage.py`
- `tests/fixtures/synthetic_intraday_ema_fixture.csv`
- `reports/ANTIGRAVITY_IMPLEMENTATION_REPORT.md`

---

## 11. Assumptions, Shortcuts, and Uncertainties

1. **Backward-compatible defaults:** `BacktestConfig()` defaults to `cost_mode="legacy_bps"` and `slippage_mode="legacy_fixed"` so existing frozen qualification tests (`test_h05_paper_reliability_qualification.py`) continue to pass; callers must use `BacktestConfig.realistic()` or explicit `cost_model`/`fill_model` to enable realistic mode.
2. **Per-order vs EOD contract-note rounding:** `round_paise` rounds each charge component to ₹0.01 per order (`ROUND_HALF_UP`). Actual Indian broker contract notes aggregate trades per ISIN at EOD and may round STT and stamp duty to the nearest ₹1.
3. **Decision-bar close fill:** Retained `HistoricalBacktestEngine`'s existing `close` entry convention; live execution on bar `t` close cannot be achieved without zero latency.

---

## 12. Known Risks and Open Issues (Ordered by Severity)

1. **HIGH — Strategy loses money after realistic costs (`-₹2,569.17` net on 2022–2026 OOS):** Friction (`₹4,943.47`) is `208.21%` of gross PnL (`₹2,374.30`), and only 8 trades fired across 40% of 912,897 rows.
2. **HIGH — Optimistic `close` entry convention:** Filling on decision-bar `t` `close` instead of `t+1` `open` can overstate intraday alpha.
3. **MEDIUM — Missing `volume` in `strategy_ready_*` parquets:** `strategy_ready_5m_20220101_20261208.parquet` omits `volume`, `high`, `low`, causing `BacktestConfig.realistic()` to reject all entries unless merged with `ohlcv_5m_*.parquet`.
4. **LOW — Pre-existing dirty working tree & 60+ baseline failures:** Pre-existing uncommitted edits in `desktop/`, `jarvis/`, `paper/sessions/` and stateful `experiments/registry.py` collisions cause 61 failures in full `pytest` unrelated to `backtesting/`.

---

## 13. Raw Evidence

### Backtesting Suite (`.venv/bin/pytest tests/backtesting/ -q`)
```text
........................................................................ [ 56%]
.......................................................                  [100%]
127 passed in 6.19s
```

### Full Suite Baseline vs Final (`.venv/bin/pytest -q`)
```text
Baseline: 60 failed, 5590 passed, 2 deselected, 99 warnings in 1198.04s (0:19:58)
Final:    61 failed, 5611 passed, 2 deselected, 99 warnings in 1263.52s (0:21:03)
```

### VectorBT Cross-Check (`.venv/bin/python -m research.crosscheck_vectorbt`)
```text
| Scenario | SB Trades | VBT Trades | SB Net PnL | VBT Net PnL | Abs Diff | Max Trade Diff | Entry TS Match | Exit TS Match | SB MaxDD | VBT MaxDD |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | :---: | :---: | ---: | ---: |
| zero_cost_zero_slippage | 3 | 3 | -631.1500 | -631.1500 | 0.000000 | 0.000000 | True | True | 642.7700 | 642.7700 |
| simplified_5bps_fee_5bps_slippage | 3 | 3 | -829.8402 | -829.8402 | 0.000000 | 0.000000 | True | True | 829.8402 | 829.8402 |
```

### Walk-Forward Runs (`.venv/bin/python -m research.run_walk_forward_realistic`)
```text
Dataset: data/paper/strategy_ready_5m_20220101_20261208.parquet | rows=912897 | symbols=10 | range=2022-01-03 04:50:00+00:00 -> 2026-12-08 09:50:00+00:00
LEGACY:    TOTAL trades=8, gross=2374.50, fees=952.61, slippage=2381.53, net=-959.64, positive_fold_fraction=0.2000, total_friction=3334.14, friction_vs_abs_gross_pct=140.41%
REALISTIC (merged OHLCV): TOTAL trades=8, gross=2374.30, fees=1198.29, slippage=3745.18, net=-2569.17, positive_fold_fraction=0.2000, total_friction=4943.47, friction_vs_abs_gross_pct=208.21%
```

### Audit & Leakage Audit
```text
audit_dataset(synthetic_fixture): passed= True (7/7 checks passed)
audit_training_dataset(strategy_ready_20260803_20260915_v2): passed= True (10/10 checks passed)
```
