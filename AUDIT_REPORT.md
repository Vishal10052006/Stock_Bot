# Phase 0 Audit Report — `Stock_Bot` Repository

**Audit Date:** 2026-12-20  
**Scope:** Full-repository forensic audit across execution, OMS, broker adapters, strategies, ML/prediction engine, backtesting, cost/fill simulation, risk/compliance, and data pipelines (1,859 Python files).  
**Target Market Detected:** **NSE India Equity Cash (Intraday MIS, 5-minute candles, `Asia/Kolkata` IST `09:15–15:30`)**, with two parallel broker tracks:
1. **Canonical Research/Paper Pipeline (`trading/` + `backtesting/` + `execution/`):** Upstox V2/V3 market data + read-only account context; live order submission is fail-closed/locked (`execution/safety.py:28,74-81`, `execution/adapters/upstox.py:24-307`).
2. **Microstructure Scalping & ML Track (`prediction_engine/` + `trading/scalping_manager.py`):** Navia REST API (`execution/navia_executor.py:101,252-279`), currently `paper_trading=True` (`prediction_engine/config.py:72-74`).

---

## Executive Summary & Severity Matrix

| Severity | Count | Key Findings |
| :--- | :---: | :--- |
| **CRITICAL** | 9 | Monolithic blocking loops halt SL/time-stop on API/WS failure; naked positions if `SL-M` placement fails; unverified HTTP fills & missing `client_order_id` in `NaviaExecutor`; plain `MARKET` orders violating NSE/MSD/67753; `BacktestConfig` & `CandidateConfig` default to `SAME_BAR_CLOSE` / `DECISION_CLOSE` (lag-0); In-sample Stage 1 probs leaked into Stage 2 in `backtest_audit.py`; OOS threshold sweep leakage; Fail-open `NaN` bug in `graded_downside_gate.py`; All OOS ablation tiers are negative-expectancy (`PF 0.553–0.731`, `DSR 0.0009`, `PBO 1.0`). |
| **HIGH** | 8 | Missing Peak Margin (20%/5x) & T2T/ESM/Segment T blocks; missing India VIX crisis breakers (>25 block, >30 flatten); missing 14:45 IST entry cutoff & 15:10–15:15 IST forced flatten in `trading/risk/`; missing 8 OPS rate limiter in `UpstoxBrokerAdapter`; no WS reconnect backfill wiring; missing static IP check & daily OAuth refresh in `NaviaExecutor`; legacy `2.0 bps` cost / `5.0 bps` slippage default in `BacktestConfig()`; global interleaved row-index embargo in `PurgedWalkForwardCV`. |
| **MEDIUM** | 5 | NSE exchange txn charge `0.00297%` vs 2026 `0.00307%` + unverified IPFT flag; Pandas-only pipeline (no Polars/DuckDB); `datetime.now()` & unseeded RNG in `paper_portfolio.py` / market structure fallbacks; `09:20–09:30` & `11:00–11:30` chop windows open in `is_blocked_ist_window()`; `BacktestEngine` lacks `TARGET_FIRST` diagnostic mode. |

---

## 1. Architecture & Process Coupling

1. **[CRITICAL] Monolithic Blocking Market-Data + Indicator + Risk + Order Loops**
   - `trading/live/canonical_live_orchestrator.py:372-383`, `trading/live/multi_stock_runtime.py:356-390`, and `trading/paper/canonical_live_orchestrator.py:424-435` execute WebSocket ingestion, candle aggregation, indicator math, ML inference, and **7 sequential synchronous HTTP `GET` calls** (`trading/live/upstox_risk_context.py:482-538`) inside a single blocking `for candle in self.market_data.run():` loop.
   - `trading/live/canonical_live_orchestrator.py:349-352`: `LiveRiskContextUnavailable` is uncaught in `process_candle()`, aborting the entire candle loop on a single HTTP timeout.
2. **[CRITICAL] Tick-Coupled SL, Trailing SL, Time-Stop & EOD Square-Off**
   - `trading/scalping_manager.py:293-348`: Hard SL checks (`ltp <= trade.hard_sl`), trailing SL updates, 15-min time-stop, and 15:15 IST EOD square-off run **only inside `on_tick()`** under a single `threading.RLock()` (`self._lock`). If the WebSocket feed stalls (`market/data/ingestion/providers/upstox/feed.py:224-316` blocks on `self._ws.recv()` and raises `RuntimeError` after 3 reconnect attempts at `feed.py:308`), `on_tick()` stops firing—halting time-stops and 15:15 IST square-off.
3. **[CRITICAL] Uncaught HTTP Timeouts Leave Open Positions Naked or Halted**
   - `execution/navia_executor.py:252-327`: Creates a new `httpx.Client(timeout=5.0)` per request and calls `resp.raise_for_status()` without catching `httpx.HTTPError` or `httpx.TimeoutException`.
   - `trading/scalping_manager.py:249-271`: Entry placement catches `(NaviaKillSwitchActiveError, NaviaRateLimitError)`, but **`SL-M` (`lines 253-262`) and `LIMIT` target (`lines 263-271`) placements are NOT wrapped in `try/except`**. A timeout on `SL-M` leaves an open live position **without a stop-loss** and never registers it in `self._active_trades`.
   - `trading/scalping_manager.py:391-413`: `_close_trade()` does not catch `httpx.HTTPError`, `httpx.TimeoutException`, or `NaviaRateLimitError` on `cancel_order` (`lines 398-400`), crashing `on_tick()` and halting SL management for all other open trades.
4. **[HIGH] Fail-Open `NaN` Bug & Missing Fail-Closed Wrappers**
   - `trading/risk/graded_downside_gate.py:26-30, 92-97, 147-159`: `min(max(float(prob), 1e-6), 1.0 - 1e-6)` propagates `NaN` in Python; subsequent `>=` comparisons evaluate `False`, falling through to `else: alloc, sl_factor, action = 1.0, 1.0, "FULL_ALLOCATION"` (fail-open!).
   - `safety/safety_manager.py:5-9`: `action.get("risk", 0) <= MAX_RISK` fails open when `"risk"` is omitted.
   - *(Positive note)*: `trading/risk/pipeline.py:67-163`, `trading/risk/engine.py:149-602`, `trading/risk/kill_switch.py:120-238`, and `trading/observation/candle_integrity.py:163-179` are properly fail-closed.

---

## 2. Order State & Execution Safety

1. **[CRITICAL] Unverified HTTP Placement & Synthetic Local Fill Assumptions (`NaviaExecutor` & `ScalpingLifecycleManager`)**
   - `execution/navia_executor.py:274-275`: Assumes `MARKET` orders immediately become `"FILLED"` at the requested `price` if the broker response omits status/fill price; never polls `get_orderbook()` or tradebook.
   - `execution/navia_executor.py:322-335`: `cancel_order()` sets `order.status = "CANCELLED"` immediately upon 2xx `DELETE`, ignoring cancel-vs-fill race conditions.
   - `trading/scalping_manager.py:324-339`: Marks `sl_order_id` or `target_order_id` filled locally (`executor.mark_order_filled`) solely because `ltp` crossed `hard_sl` or `target_price`, without querying broker order status.
2. **[CRITICAL] Missing `client_order_id` (Idempotency Key) on Live Broker Payloads**
   - `execution/navia_executor.py:206, 256-265`: Generates a local `order_id` but does **not** send a deterministic `client_order_id` / idempotency key in the REST JSON payload (only `tag="SCALP_ENTRY"`). Network timeout retries risk duplicate live orders.
3. **[CRITICAL] Absent Partial-Fill, Out-of-Order Fill & EOD Reconciliation in Live Path**
   - `execution/navia_executor.py:47`: `BrokerOrder.status` only models `OPEN | FILLED | CANCELLED | REJECTED` — no `PARTIAL_FILL`, `filled_qty`, `cum_qty`, or `exec_id` deduplication.
   - `NaviaExecutor.get_orderbook()` (`line 348`) and `get_positions()` (`line 355`) are **never called** by `ScalpingLifecycleManager` at startup, on reconnect, or after 15:15 IST EOD square-off (`self._positions` at `line 111` is never populated).
   - Boolean flags used in place of state machines: `runner_mode: bool`, `breakeven_armed: bool` (`trading/scalping_manager.py:72-73`), `symbol_already_open: bool` (`trading/live/upstox_risk_context.py:34`).
   - *(Positive note)*: `execution/engine.py:234-845` (`ExecutionEngine` + `OrderStateMachine`) already implements deterministic `SB-<sha256>` client order IDs, `PARTIALLY_FILLED`, cancel-race transitions, `UNKNOWN` recovery, and `reconcile_positions()`, **but it is not wired into `scalping_manager.py` or `trading/live/`**.

---

## 3. Look-Ahead, Data Leakage & Intrabar Ambiguity

1. **[CRITICAL] Lag-0 Same-Bar Close Execution Defaults**
   - `backtesting/engine.py:64, 395-404`: `BacktestConfig.fill_timing_mode` defaults to `FillTimingMode.SAME_BAR_CLOSE`, filling signals at bar `t`'s `close`. (`NEXT_BAR_OPEN` is opt-in, though `edge_validation/runner.py:248-249` enforces it.)
   - `trading/signals/models.py:39` & `trading/signals/candidate.py:224-226`: `CandidateConfig.entry_method` defaults to `"DECISION_CLOSE"`.
2. **[CRITICAL] In-Sample Stage 1 Predictions Leaked into Stage 2 (`prediction_engine/backtest_audit.py`)**
   - `prediction_engine/backtest_audit.py:253-277`: `s1_lgbm.fit(X_tr, y_tr)` is followed by `s1_lgbm.predict_proba_aligned(X_tr)` to train `Stage2MetaLabeler`, leaking 160-tree Stage 1 in-sample overfit into Stage 2. *(Note: `scripts/run_ablation_benchmark.py:55-68` fixed this via `_date_grouped_oof_probs`, but `backtest_audit.py` still contains the leak.)*
3. **[CRITICAL] OOS Threshold Selection Leakage**
   - `prediction_engine/backtest_audit.py:309-321`: Sweeps `thresholds = (0.62, 0.65, 0.68, 0.70, 0.72)` on combined OOS predictions and selects `best_row` on the same OOS set.
   - `prediction_engine/models.py:185-234`: `Stage2MetaLabeler` uses `CalibratedClassifierCV(cv=StratifiedKFold(...))` without purging overlapping triple-barrier spans across calibration folds.
4. **[HIGH] Global Row-Index Embargo on Interleaved Multi-Symbol Data**
   - `prediction_engine/labeling.py:149-178` & `prediction_engine/config.py:120`: `embargo_bars=15` counts global interleaved rows across 25 symbols (< 1 bar per symbol), rather than per-symbol or trading-date embargo.
5. **[MEDIUM] Intrabar Ambiguity, Gap-Through & Passive Limit Realism**
   - `backtesting/engine.py:570-629`: Implements pessimistic `STOP_FIRST` precedence, **but lacks a `TARGET_FIRST` diagnostic toggle** for sensitivity auditing.
   - `prediction_engine/labeling.py:67-115`: `compute_triple_barrier_labels` records exact `tp_pct` / `-sl_pct` without gap-through slippage at `open[k]`.
   - `backtesting/fills.py:33-34, 68`: Implements `FillType.MARKET` only (no passive limit simulation). `execution/adapters/paper.py:118-183` enforces trade-through by `>= 1 tick` (`limit_px +/- tick`), though `queue_ahead_qty` (`line 124`) is unused.
   - `ml/evaluation/paper_portfolio.py:376`: Unseeded `np.random.randint(...)` in block bootstrap.
   - `trading/strategy/multi_timeframe_confirmation.py:308` & `trading/market_structure/microstructure_engine.py:721`: Fallback `datetime.now()` calls.
6. **Data Hygiene (Corporate Actions, Survivorship & Pipeline)**
   - **No Polars or DuckDB** is installed or used; all pipelines use Pandas (`pandas 3.0.5`) over Parquet/CSV/JSON.
   - Corporate actions (`market/data/historical/corporate_actions_engine.py:126-243`) and NIFTY 50 point-in-time constituents (`point_in_time_universe.py:1-348`) exist, **but `HistoricalBacktestEngine` (`backtesting/engine.py:229-234`) reads raw `close`/`open`/`high`/`low`** rather than `adj_*`, and `validation/signal_quality_engine.py:67-78` uses a fixed 10-symbol list.

---

## 4. Transaction Cost & Microstructure Friction Audit

### Current Codebase Schedules vs. 2026 NSE Benchmark
1. **`backtesting/costs.py` + `config/costs/nse_intraday_equity_upstox.json`:**
   - Brokerage: `min(0.1%, ₹20/order)` (Upstox; higher than Zerodha's `0.03%` cap `₹20` below `₹66,667` notional).
   - STT: `0.025%` sell-side (matches 2026).
   - Exchange Txn: `0.00297%` both sides (**0.01 bps below 2026 NSE `0.00307%`**), plus separate `0.0001%` IPFT flagged `"verified": false`.
   - SEBI: `0.0001%` both sides; Stamp: `0.003%` buy-side; GST: `18%` on `brokerage + exchange_txn + sebi + ipft`.
2. **`validation/cost_model.py:22-99`:** Uses `min(0.03%, ₹20)` brokerage (Zerodha-style), `0.00297%` exchange txn (missing `0.00307%`), and `5.0 bps/side` (`10 bps` RT) slippage.
3. **`BacktestConfig()` Default (`backtesting/engine.py:62-63`, `broker_simulator.py:24-25`):** Defaults to `cost_mode="legacy_bps"` (`2.0 bps` fee + `5.0 bps` slippage) unless `BacktestConfig.realistic()` is explicitly called.
4. **Ablation Benchmark (`scripts/run_ablation_benchmark.py:106`, `prediction_engine/config.py:115-117`):** Uses `8.55 bps` round-trip (`3.55 bps` statutory + `3.0 bps` slippage + `2.0 bps` spread).

### Friction-Adjusted Break-Even Win Rate ($p_{BE} = \frac{S + C}{S(R + 1)}$)

| Strategy Configuration | Stop $S$ (bps) | R:R ($R$) | Friction $C$ (bps) | Frictionless $p_{BE}$ | **Friction-Adjusted $p_{BE}$** | Observed OOS Win Rate |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| Scalping Fallback (`prediction_engine/config.py:79-80`) | 30.0 | 1.50 | 8.55 | 40.00% | **51.40%** | 37.87%–42.25% (**-9 to -14% gap**) |
| Scalping Fallback + 2026 Nifty 50 (`C=11.0 bps`) | 30.0 | 1.50 | 11.00 | 40.00% | **54.67%** | 37.87%–42.25% |
| Scalping ATR Min Clamp (`config.py:85-90`) | 15.0 | 1.67 | 8.55 | 37.45% | **58.80%** | **Tight-stop trap** |
| Scalping ATR Min Clamp + Midcap (`C=22.0 bps`) | 15.0 | 1.67 | 22.00 | 37.45% | **92.38%** | **Unviable** |
| Canonical Spec (`TRADING_SPECIFICATION.md:274-327`) | 50.0 | 1.50 | 16.25 | 40.00% | **53.00%** | — |
| Canonical Spec Stress (`TRANSACTION_COST_ACCOUNTING_SPECIFICATION.md:38`) | 50.0 | 1.50 | 32.25 | 40.00% | **65.80%** | — |

---

## 5. Regime & Universe Exposure

- `prediction_engine/config.py:15-41` & `universe.py:84-169` restrict to 25 liquid NSE large-caps and rank Top 5–10 by RVOL/Gap/Spread.
- **Gap in `prediction_engine/features.py:83-99`:** `is_blocked_ist_window()` allows entries during `09:20–11:30` and `13:30–15:00`, failing to block **opening spread noise (`09:20–09:30`)** and **early midday chop (`11:00–11:30`)**.
- **Gap in `trading/strategy/baseline.py` & `engine.py`:** No intraday IST time-of-day filter at all (relies solely on `TREND_UP`/`TREND_DOWN` and `rvol >= 1.0`).

---

## 6. 2026 Regulatory & Broker Compliance (NSE / SEBI)

| 2026 Requirement | `NaviaExecutor` / `ScalpingManager` | `Upstox` / `ExecutionEngine` / `trading/risk` |
| :--- | :--- | :--- |
| **No Plain `MARKET` Orders (NSE/MSD/67753)** | **FAIL** (`scalping_manager.py:249,405` hardcodes `MARKET`; `SL-M` at `257`) | **PARTIAL** (`upstox.py:34` `market_protection=-1` default; `engine.py:66` defaults `MARKET`) |
| **10 OPS Cap (8 OPS Headroom)** | **PARTIAL** (`10/sec` in `navia_executor.py:133-148`, no 8 OPS headroom) | **FAIL** (No OPS rate limiter in `UpstoxBrokerAdapter` or `trading/risk/`) |
| **Static IP Verification** | **FAIL** (Not checked in `NaviaExecutor`) | **PARTIAL** (Read-only `upstox_risk_context.py:341-360` checks `UDAPI1221`; not gated in adapter) |
| **Daily OAuth/2FA Token Refresh** | **FAIL** (Static `NAVIA_ACCESS_TOKEN` env var) | **FAIL** (Static `UPSTOX_ACCESS_TOKEN` env var; halts on 401) |
| **Peak Margin (20%/5x) & T2T/ESM/Seg-T** | **FAIL** (Not checked) | **FAIL** (No Peak Margin or T2T/ESM/Seg-T block in `trading/risk/`) |
| **India VIX Crisis Breaker (>25 / >30)** | **FAIL** (Not implemented) | **FAIL** (`INDIA VIX` fetched for context only; no >25 block / >30 flatten) |
| **Kill Switches (3% Day / 6% Wk / 10% DD)** | **PARTIAL** (Daily loss in `config.py:102`) | **PARTIAL** (1.5% daily loss enforced; **no weekly 6%**, **no latched 10% DD**) |
| **Session Gates (14:45 Cutoff / 15:10–15:15 Flatten)** | **PARTIAL** (15:10 cutoff, 15:15 flatten—*only inside `on_tick()`*) | **FAIL** (Not implemented in `trading/risk/` or `trading/observation/`) |
| **WS Reconnect Backfill & EOD Reconciliation** | **FAIL** (Never reconciles `get_orderbook()`/`get_positions()`) | **PARTIAL** (`session_backfill.py` exists but is not wired to WS reconnect) |

---

## Baseline Performance Table (Leak-Free OOS, 2024-12-18 to 2026-12-08, 489 Trading Days)

Source: `artifacts/ablation_benchmark_report.json` (generated by `scripts/run_ablation_benchmark.py` under **Stop-First** pessimistic intrabar ordering, `bar[t+1].open` entry, taker slippage, and `8.55 bps` round-trip cost). *Note: `TARGET_FIRST` diagnostic ordering is not yet implemented in `backtesting/engine.py` or `scripts/audit_ablation_leakage.py` (scheduled for Phase 1).*

| Ablation Tier | Trades (Active Days) | Win Rate | Profit Factor | Total Return | Max DD | Daily Sharpe | CPCV Mean Sharpe | DSR | PBO |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Row A:** Baseline v1.0 causal + 30/45bps | 0 (0) | 0.00% | 0.000 | 0.00% | 0.00% | 0.000 | 0.000 | 0.0000 | 1.00 |
| **Row B:** + Phase 1/2 OHLCV context | 3,121 (482) | 39.92% | 0.553 | -78.08% | 78.51% | -8.294 | -8.326 | 0.0000 | 1.00 |
| **Row C:** + ATR Barrier + Net-Edge Gate | 2,939 (435) | 37.87% | 0.624 | -71.17% | 71.94% | -7.090 | -7.076 | 0.0000 | 1.00 |
| **Row D:** + OOF Calibration + Conf Sizing | 3,051 (435) | 38.51% | 0.637 | -17.72% | 18.00% | -7.236 | — | — | — |
| **Row D2:** + Calibrated Net-EV Gate (`>=3 bps`) | 187 (90) | 42.25% | 0.731 | -1.15% | 1.35% | -1.484 | -1.548 | 0.0009 | 1.00 |
| **Placebo:** Row C +100-bar shifted features | 2,389 (—) | 37.42% | 0.625 | -58.47% | — | -6.390 | — | — | — |

**Baseline Diagnosis:** The current M1/scalping pipeline has **negative gross expectancy (`-1.14` to `-1.46 bps` before costs)** and performs identically to the `+100-bar` shifted placebo (`PF 0.624 vs 0.625`). Adding ML meta-labeling on top of raw noise without fixing M1's structural edge (e.g., RVOL "Stocks in Play" screening, causal regime routing, and >= 50 bps ATR stops) will not produce positive net-of-cost alpha.

---

## Tailored Phase 1–4 Implementation Plan

1. **Phase 1 (Data Hygiene, 2026 Cost Engine & Leakage Tests):**
   - Install/adopt `polars` + `duckdb` over partitioned Parquet (`core/data_pipeline.py`).
   - Implement exact 2026 NSE cost schedule (`core/costs.py` with `0.00307%` NSE txn, `min(0.03%, ₹20)` Zerodha/discount brokerage, `0.025%` STT, `0.0001%` SEBI, `0.003%` Stamp, `18%` GST, liquidity-tiered slippage) and dual-mode `STOP_FIRST` / `TARGET_FIRST` + >=1-tick passive limit fill simulator (`core/fills.py`).
   - Add automated prefix-invariance suite (`tests/test_leakage.py`) and initialize `experiments/trial_ledger.jsonl`.
2. **Phase 2 (Decoupled 5-Stage Architecture, 7-State OMS & 2026 Compliance):**
   - Implement `engine/feed.py`, `engine/strategy.py`, `engine/rms.py`, `engine/oms.py` (SQLite/WAL + 7-state FSM), `engine/adapter.py` (Marketable Limit Orders replacing `MARKET`, static IP check, 8 OPS token bucket, WS reconnect backfill), and `jobs/reconcile_eod.py`.
   - Fix `graded_downside_gate.py` fail-open `NaN` bug and add `tests/test_chaos_replay.py`.
3. **Phase 3 (Precision-Lifting Overlay):**
   - Wrap existing M1 (`trading/strategy/baseline.py` / ORB+VWAP) with `alpha/screener.py` (NSE Group I / Nifty 100, Price >= ₹50, ADV >= 200k, Top-20 RVOL >= 100%), `alpha/regime.py` (09:30–11:00 & 13:30–14:30 breakout vs 11:00–13:30 VWAP fade, 14-bar CHOP, ADX, causal filtered HMM), `ml/labeling.py` (Triple-Barrier with >=50 bps stop & R >= 1.5), `ml/meta_model.py` (orthogonal features + regularized RF/LightGBM + Pareto sweep), and `ml/sizing.py` (Platt/Isotonic + Chapter 10 Half-Kelly).
4. **Phase 4 (Institutional Validation & Promotion Gates):**
   - Implement `validation/suite.py`: CPCV(N=6, k=2) + PBO, WFA (>=5 cycles, WFE >= 50%), DSR (>= 0.95 from `experiments/trial_ledger.jsonl`), and single untouched holdout evaluation.
