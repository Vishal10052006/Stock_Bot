# Antigravity Report 2 — Failure Forensics, Fill Timing, Signal Funnel, Sensitivity & Cost Verification

**Branch:** `feat/realistic-costs-slippage-crosscheck`  
**Date:** 2026-12-19  

---

## Executive Summary (Upload-Ready)

1. **Task 1 (Pytest Failure Forensics):** The `+1` failure (`tests/research/test_strategy_hypothesis_builder.py::test_controlled_backtest_bridge_against_real_dataset`) is caused by a collision in `.stock_bot_runtime/experiments.jsonl` (`DEFAULT_EXPERIMENT_REGISTRY_PATH = Path(".stock_bot_runtime/experiments.jsonl")` in `experiments/registry.py:25`) left by an earlier test run before `BacktestConfig()` default was restored to `legacy_bps`. In a clean git clone (`/tmp/stockbot_clean_clone`), the test **passed twice in a row** (`4.85s`, `4.51s`) on `feat/realistic-costs-slippage-crosscheck`, while on `main` the test file does not exist (`ERROR: file or directory not found`). All **60 baseline failures** are pre-existing on `feat/module1-paper-evidence-integrity` (block-state assertions expecting Block 4/5 instead of 6, uncommitted desktop/voice UI/HTTP route mismatches, and prospective session count assertions).
2. **Task 2 (Fill-Timing Modes & VectorBT Cross-Check):** Added `FillTimingMode` (`SAME_BAR_CLOSE` legacy default, `NEXT_BAR_OPEN`, `DELAY_N_BARS`) to `backtesting/engine.py`. Confirmed `vectorbt==1.2.2` matches Stock_Bot to machine precision (`max_per_trade_pnl_diff <= 3.75e-12`) under both `SAME_BAR_CLOSE` (used in the earlier `1e-12` match) and `NEXT_BAR_OPEN` (with `vectorbt` shifted to `t+1` open).
3. **Task 3 (Signal Funnel):** Across the 5 OOS folds of `strategy_ready_5m_20220101_20261208.parquet` (364,536 OOS bars), **6,683 strategy signals** fired, of which **6,672 (99.84%) were rejected by `RiskEngine`** for `"Maximum gross exposure would be exceeded."` and 4 for `"Symbol already has an open position."`, leaving only **7 entry fills** (8 trade outcomes). Zero fills were rejected for zero volume or capped by the 10% participation limit.
4. **Task 4 (Slippage Sensitivity Matrix):** Across all **12 combinations** (`0.5x`, `1.0x`, `1.5x`, `2.0x` slippage × `SAME_BAR_CLOSE`, `NEXT_BAR_OPEN`, `DELAY_2_BARS`), total Net PnL is **strictly negative in every case** (`-₹698.43` to `-₹14,238.12`). Moving from `SAME_BAR_CLOSE` (`1.0x`) to `NEXT_BAR_OPEN` (`1.0x`) worsens Net PnL from `-₹2,569.17` to `-₹8,058.84` (and flips Gross PnL from `+₹2,374.30` to `-₹348.23`).
5. **Task 5 (Full OOS Trade Ledger):** Extracted every OOS trade (8 trades under `SAME_BAR_CLOSE`, 10 under `NEXT_BAR_OPEN`), showing exact symbol, UTC timestamps, side, qty, entry/exit prices, gross, fees, slippage, net, and exit reason.
6. **Task 6 (Volume Merge & No-Lookahead):** Verified `strategy_ready_5m` (`04:50–09:50 UTC`) and `ohlcv_5m` (`03:45–09:50 UTC`) both use **bar-open UTC timestamps**; joining on `["timestamp", "symbol"]` yields `missing_volume = 0`, `zero_volume = 1,695`, and `max_close_diff = 0.0`. Added `tests/backtesting/test_volume_merge_causality.py` proving future `high`/`low`/`volume` perturbations do not alter prior fills.
7. **Task 7 (Cost-Config Verification):** Fetched `https://upstox.com/brokerage-charges/` directly via `curl`. Brokerage, STT, NSE exchange txn, SEBI, stamp duty, and GST are **VERIFIED** directly from that page. `nseindia.com` returned a JS-rendered shell without the rate in raw `curl`, so `exchange_txn.source_url` was updated to `https://upstox.com/brokerage-charges/`. **IPFT** was marked **`UNVERIFIED`** (`verified: false`) because `upstox.com/brokerage-charges/` states both `"combined with Transaction Charges"` and `"₹0.01 per crore"` in its table, conflicting with `₹10 per crore` (`0.000001`).

---

## Task 1: Pytest Failure Forensics & Baseline Grouping

### 1A. Isolated Run on Current Branch (Main Workspace)
```text
$ .venv/bin/pytest tests/research/test_strategy_hypothesis_builder.py::test_controlled_backtest_bridge_against_real_dataset -v
FAILED tests/research/test_strategy_hypothesis_builder.py::test_controlled_backtest_bridge_against_real_dataset
>               raise ValueError(
                    f"Conflicting experiment registration detected: experiment_id '{definition.experiment_id}' already registered with different content"
                )
E               ValueError: Conflicting experiment registration detected: experiment_id 'EXP-HYPO-SYNTH-ITC-1.0.0' already registered with different content
experiments/registry.py:478: ValueError
============================== 1 failed in 4.65s ===============================
```
Root cause: `experiments/registry.py:25` sets `DEFAULT_EXPERIMENT_REGISTRY_PATH = Path(".stock_bot_runtime/experiments.jsonl")`. During `task-115` (before `BacktestConfig()` default was restored to `legacy_bps`), that test wrote `EXP-HYPO-SYNTH-ITC-1.0.0` with realistic-cost metrics into `.stock_bot_runtime/experiments.jsonl`, causing subsequent `legacy_bps` runs in the same workspace to collide.

### 1B. Clean Clone Verification (`/tmp/stockbot_clean_clone`)
```text
=== BRANCH: feat/realistic-costs-slippage-crosscheck ===
tests/research/test_strategy_hypothesis_builder.py::test_controlled_backtest_bridge_against_real_dataset PASSED [100%]
============================== 1 passed in 4.85s ===============================
(Re-run in clean clone: 1 passed in 4.51s)

=== BRANCH: main ===
ERROR: file or directory not found: tests/research/test_strategy_hypothesis_builder.py::test_controlled_backtest_bridge_against_real_dataset
============================ no tests ran in 0.00s =============================
```

### 1C. All 60 Pre-Existing Baseline Failures Grouped by Cause
From Phase 0 baseline (`60 failed, 5590 passed, 2 deselected in 1198.04s`):
- **Group A — Block 4/5 vs Block 6 Governance & Ledger State (15 failures):** `tests/ml/test_block4_outcome_processing.py`, `test_block5_initialization_and_reconciliation.py`, `test_block5_prospective_monitoring.py` (x2), `test_final_probability_discrepancy_reconciliation.py`, `test_p0_final_audit.py`, `test_phase5_2_42_integer_ledger.py`, `test_phase5_2_43_order_portfolio_consistency.py`, `test_phase5_2_44_block5_prospective_observation.py`, `test_phase5_2_45_block5_coverage_and_reference_audit.py`, `test_post_audit_block5_governance.py` (x2), `test_probability_audit.py`, `tests/integration/test_phase5_2_49_operational_continuation.py` (x2). Assertions expect block `4` or `5` while persisted workspace state is at `6` (or 11-symbol universe vs 5).
- **Group B — Jarvis Voice/STT/Audio HTTP & DOM Contracts (18 failures):** `tests/jarvis/test_audio_device_bridge.py` (x4), `test_desktop_voice_intent_loop.py`, `test_minimal_intelligence_loop_phase2.py`, `test_production_qualification.py`, `test_stt.py` (x4), `test_voice_session.py` (x7). HTTP 404 on removed/changed voice endpoints, missing DOM IDs, `KeyError: 'device'`.
- **Group C — Desktop UI & Read-Model Endpoints (13 failures):** `tests/desktop/test_conversation_interface.py`, `test_live_market_data_synchronization.py`, `test_prospective_api.py`, `test_snapshot_bridge.py`, `test_stock_details_symbol_switching_sync.py`, `test_stock_details_workspace.py` (x3), `test_trade_decision_and_news_risk_remediation.py` (x2), `test_unified_desktop_shell.py` (x2), `test_workflow_dashboard.py`. Pre-existing uncommitted `desktop/` edits.
- **Group D — Prospective Observation & Paper Evidence Counts (11 failures):** `tests/observation/test_controlled_observation_qualification.py` (x2), `tests/trading/test_phase4_8_prospective_operations.py` (x3), `test_phase4_9_live_shadow_operations.py`, `test_phase4_10_host_connectivity_and_live_feed.py`, `test_phase4_11_first_prospective_observation.py`, `test_phase4_12_dual_tier_and_ip_resolution.py`, `test_phase4_17_production_scheduler_runtime_integration.py` (x2). Assertions expect `0` prospective sessions or old session IDs/IPs while workspace has `13` sessions (`SESSION-20261217-STAGE-B`).
- **Group E — Other Pre-Existing Gate Checks (3 failures):** `tests/multi_stock/test_live_data_timestamp_integrity.py`, `tests/nse_universe/test_v1_gates.py`, `tests/test_freshness_and_market_review_recovery.py`.

---

## Task 2: Fill-Timing Modes & VectorBT Cross-Check

- **Implemented in `backtesting/engine.py`:** `FillTimingMode.SAME_BAR_CLOSE` (legacy default), `FillTimingMode.NEXT_BAR_OPEN` (1-bar delay, fills at `t+1` `open`), `FillTimingMode.DELAY_N_BARS` (configurable `fill_delay_bars >= 1`, fills at `t+N` `open`). Pending entries are cancelled at `session_end` or `final_timestamp` so no overnight carry occurs.
- **Convention used in earlier `1e-12` match:** `SAME_BAR_CLOSE` (entry at bar `t` `close`, exit at `session_end` `close`).
- **VectorBT Cross-Check Output (`.venv/bin/python -m research.crosscheck_vectorbt`):**
```text
| Scenario | SB Trades | VBT Trades | SB Net PnL | VBT Net PnL | Abs Diff | Max Trade Diff | Entry TS Match | Exit TS Match | SB MaxDD | VBT MaxDD |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | :---: | :---: | ---: | ---: |
| zero_cost_zero_slippage_same_bar_close | 3 | 3 | -631.1500 | -631.1500 | 0.000000 | 0.000000 | True | True | 642.7700 | 642.7700 |
| simplified_5bps_same_bar_close | 3 | 3 | -829.8402 | -829.8402 | 0.000000 | 0.000000 | True | True | 829.8402 | 829.8402 |
| zero_cost_next_bar_open | 3 | 3 | -631.1500 | -631.1500 | 0.000000 | 0.000000 | True | True | 642.7700 | 642.7700 |
```
- **Tests:** `tests/backtesting/` passed **132/132** (`12.50s`), including 4 new tests in `tests/backtesting/test_fill_timing_modes.py`.

---

## Task 3: Signal Funnel Diagnostic (2022–2026 5m Walk-Forward, `1.0x` Slippage, `SAME_BAR_CLOSE`)

| Fold | Bars | Signals | Risk Approved | Risk Rejected | Fills | Zero-Vol Rejected | Cap-Unfilled Orders | Rejection Reasons |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 1 | 72906 | 1690 | 2 | 1688 | 2 | 0 | 0 (0.0) | `{'Maximum gross exposure would be exceeded.': 1687, 'Symbol already has an open position.': 1}` |
| 2 | 72930 | 686 | 0 | 686 | 0 | 0 | 0 (0.0) | `{'Maximum gross exposure would be exceeded.': 686}` |
| 3 | 72900 | 852 | 4 | 848 | 4 | 0 | 0 (0.0) | `{'Maximum gross exposure would be exceeded.': 845, 'Symbol already has an open position.': 3}` |
| 4 | 72900 | 2063 | 1 | 2062 | 1 | 0 | 0 (0.0) | `{'Maximum gross exposure would be exceeded.': 2062}` |
| 5 | 72900 | 1392 | 0 | 1392 | 0 | 0 | 0 (0.0) | `{'Maximum gross exposure would be exceeded.': 1392}` |

---

## Task 4: Slippage Sensitivity Matrix (`0.5x`, `1.0x`, `1.5x`, `2.0x` × 3 Fill Modes)

| Fill Mode | Slip Scale | Fold | Trades | Gross PnL | Fees | Slippage | Net PnL |
| --- | ---: | --- | ---: | ---: | ---: | ---: | ---: |
| SAME_BAR_CLOSE | 0.5x | **TOTAL** | **8** | **2374.50** | **1198.99** | **1873.94** | **-698.43** |
| SAME_BAR_CLOSE | 1.0x | **TOTAL** | **8** | **2374.30** | **1198.29** | **3745.18** | **-2569.17** |
| SAME_BAR_CLOSE | 1.5x | **TOTAL** | **8** | **2359.60** | **1197.37** | **5614.09** | **-4451.86** |
| SAME_BAR_CLOSE | 2.0x | **TOTAL** | **8** | **2359.60** | **1197.13** | **7485.45** | **-6322.98** |
| NEXT_BAR_OPEN | 0.5x | **TOTAL** | **10** | **-348.23** | **1537.00** | **3086.86** | **-4972.09** |
| NEXT_BAR_OPEN | 1.0x | **TOTAL** | **10** | **-348.23** | **1536.89** | **6173.72** | **-8058.84** |
| NEXT_BAR_OPEN | 1.5x | **TOTAL** | **10** | **-350.53** | **1535.87** | **9255.41** | **-11141.81** |
| NEXT_BAR_OPEN | 2.0x | **TOTAL** | **10** | **-364.53** | **1535.38** | **12338.21** | **-14238.12** |
| DELAY_2_BARS | 0.5x | **TOTAL** | **10** | **806.27** | **1538.51** | **2221.01** | **-2953.25** |
| DELAY_2_BARS | 1.0x | **TOTAL** | **10** | **817.02** | **1537.25** | **4439.27** | **-5159.50** |
| DELAY_2_BARS | 1.5x | **TOTAL** | **10** | **817.02** | **1537.06** | **6658.91** | **-7378.95** |
| DELAY_2_BARS | 2.0x | **TOTAL** | **10** | **811.32** | **1536.14** | **8872.10** | **-9596.92** |

*(Full per-fold breakdown for all 12 scenarios is in `research/run_phase4_diagnostics.py` output.)*

---

## Task 5: Full OOS Trade Ledger (`1.0x` Slippage)

### 5A. `SAME_BAR_CLOSE` (8 Trade Outcomes)
| Fold | Symbol | Entry Time | Exit Time | Side | Qty | Entry Px | Exit Px | Gross | Fees | Slippage | Net | Exit Reason |
| ---: | --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 1 | LT | 2025-04-08T03:45:00+00:00 | 2025-04-08T04:20:00+00:00 | LONG | 109.0 | 3150.3638 | 3122.9325 | -2479.83 | 168.17 | 510.17 | -3158.18 | STOP_OR_END |
| 1 | LT | 2025-04-09T03:55:00+00:00 | 2025-04-09T04:55:00+00:00 | SHORT | 107.0 | 3117.2010 | 3125.3384 | -428.00 | 165.59 | 442.71 | -1036.30 | MAX_HOLDING_EXPIRY |
| 3 | ITC | 2026-01-01T09:20:00+00:00 | 2026-01-01T09:55:00+00:00 | SHORT | 943.0 | 364.3064 | 364.2696 | 660.10 | 169.08 | 625.46 | -134.44 | SESSION_END_FLATTEN |
| 3 | SBIN | 2026-02-02T04:30:00+00:00 | 2026-02-02T05:20:00+00:00 | SHORT | 159.0 | 1006.8574 | 996.0976 | 1867.63 | 92.04 | 156.83 | 1618.76 | TARGET_OR_SIGNAL |
| 3 | SBIN | 2026-02-02T04:30:00+00:00 | 2026-02-02T05:30:00+00:00 | SHORT | 160.0 | 1006.8574 | 995.8325 | 1904.00 | 92.48 | 140.02 | 1671.50 | MAX_HOLDING_EXPIRY |
| 3 | SBIN | 2026-02-02T06:40:00+00:00 | 2026-02-02T07:40:00+00:00 | LONG | 318.0 | 1015.7022 | 1016.9522 | 890.40 | 161.89 | 492.90 | 235.61 | MAX_HOLDING_EXPIRY |
| 3 | INFY | 2026-02-16T03:55:00+00:00 | 2026-02-16T04:55:00+00:00 | SHORT | 259.0 | 1346.6894 | 1349.1790 | 51.80 | 171.00 | 696.60 | -815.80 | MAX_HOLDING_EXPIRY |
| 4 | AXISBANK | 2026-04-06T03:45:00+00:00 | 2026-04-06T04:45:00+00:00 | LONG | 306.0 | 1207.0770 | 1204.5532 | -91.80 | 178.04 | 680.49 | -950.33 | MAX_HOLDING_EXPIRY |

### 5B. `NEXT_BAR_OPEN` (10 Trade Outcomes)
| Fold | Symbol | Entry Time | Exit Time | Side | Qty | Entry Px | Exit Px | Gross | Fees | Slippage | Net | Exit Reason |
| ---: | --- | --- | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 1 | RELIANCE | 2025-04-08T03:50:00+00:00 | 2025-04-08T04:05:00+00:00 | LONG | 312.0 | 1185.5505 | 1174.3092 | -2499.48 | 177.45 | 1007.79 | -3684.72 | STOP_OR_END |
| 1 | LT | 2025-04-08T03:50:00+00:00 | 2025-04-08T04:20:00+00:00 | LONG | 109.0 | 3155.5009 | 3122.9325 | -2659.68 | 168.21 | 890.27 | -3718.17 | STOP_OR_END |
| 1 | SBIN | 2025-04-08T03:50:00+00:00 | 2025-04-08T04:50:00+00:00 | LONG | 424.0 | 766.6068 | 764.4334 | 0.00 | 162.27 | 921.51 | -1083.78 | MAX_HOLDING_EXPIRY |
| 1 | LT | 2025-04-09T04:00:00+00:00 | 2025-04-09T05:00:00+00:00 | SHORT | 106.0 | 3116.8918 | 3126.1845 | -530.00 | 164.48 | 455.03 | -1149.51 | MAX_HOLDING_EXPIRY |
| 3 | ITC | 2026-01-01T09:25:00+00:00 | 2026-01-01T09:55:00+00:00 | SHORT | 943.0 | 364.3910 | 364.2696 | 660.10 | 169.11 | 545.67 | -54.68 | SESSION_END_FLATTEN |
| 3 | SBIN | 2026-02-02T04:35:00+00:00 | 2026-02-02T05:20:00+00:00 | SHORT | 159.0 | 1006.7026 | 996.0976 | 1867.63 | 92.03 | 181.43 | 1594.17 | TARGET_OR_SIGNAL |
| 3 | SBIN | 2026-02-02T04:35:00+00:00 | 2026-02-02T05:35:00+00:00 | SHORT | 160.0 | 1006.7026 | 993.8618 | 2240.00 | 92.45 | 185.46 | 1962.09 | MAX_HOLDING_EXPIRY |
| 3 | SBIN | 2026-02-02T06:45:00+00:00 | 2026-02-02T07:45:00+00:00 | LONG | 318.0 | 1016.3723 | 1013.7747 | -286.20 | 161.63 | 539.84 | -987.67 | MAX_HOLDING_EXPIRY |
| 3 | INFY | 2026-02-16T04:00:00+00:00 | 2026-02-16T05:00:00+00:00 | SHORT | 259.0 | 1348.0855 | 1346.5958 | 828.80 | 171.06 | 442.95 | 214.79 | MAX_HOLDING_EXPIRY |
| 4 | AXISBANK | 2026-04-06T03:50:00+00:00 | 2026-04-06T04:50:00+00:00 | LONG | 306.0 | 1209.0088 | 1205.8285 | 30.60 | 178.20 | 1003.76 | -1151.36 | MAX_HOLDING_EXPIRY |

---

## Task 6: Volume Merge Verification & No-Lookahead Proof

- **Join keys:** `["timestamp", "symbol"]` (`how="left"`).
- **Timestamp convention:** Both `strategy_ready_5m_20220101_20261208.parquet` (`04:50–09:50 UTC`, i.e., `10:20–15:20 IST`) and `ohlcv_5m_20220101_20261208.parquet` (`03:45–09:50 UTC`, i.e., `09:15–15:20 IST`) use **bar-open UTC timestamps**.
- **Merge integrity:** `strat_rows=912,897`, `merged_rows=912,897`, `missing_volume=0`, `zero_volume=1,695`, `max_close_diff=0.0`.
- **No-lookahead test:** `tests/backtesting/test_volume_merge_causality.py::test_volume_merge_has_no_future_lookahead` perturbs bar 0 `high`/`low` and bar 1 `high`/`low`/`volume` after merging and proves bar 0 entry `fill_price` and `slippage_cost` are unchanged.

---

## Task 7: Cost-Config URL Verification Audit

| Charge | Config Value | URL Fetched? | Observed Text on `upstox.com/brokerage-charges/` | Status |
| --- | ---: | --- | --- | --- |
| `brokerage.rate` | `0.001` | Yes (`curl`) | `₹20 per executed order or 0.1% (whichever is lower)` | **VERIFIED** |
| `brokerage.cap_per_order` | `20.0` | Yes (`curl`) | `₹20 per executed order or 0.1% (whichever is lower)` | **VERIFIED** |
| `stt` | `0.00025` | Yes (`curl`) | `STT/CTT (From 1st October 2024): 0.025% on the sell side` | **VERIFIED** |
| `exchange_txn` | `0.0000297` | Yes (`upstox.com`); `nseindia.com` JS-shell | `NSE: 0.00297% per trade on buy & sell.` | **VERIFIED** (via Upstox) |
| `sebi` | `0.000001` | Yes (`curl`) | `SEBI Charges: ₹10/crore` | **VERIFIED** |
| `stamp_duty` | `0.00003` | Yes (`curl`) | `0.003% or ₹300 / crore on buy side` | **VERIFIED** |
| `gst` | `0.18` | Yes (`curl`) | `18% (on brokerage + transaction charges + IPFT charges)` | **VERIFIED** |
| `ipft` | `0.000001` | Yes (`curl`) | Page states both `"combined with Transaction Charges"` and `"₹0.01 per crore"` | **UNVERIFIED** (`verified: false`) |

---

## Risks & Anything Still Unproven

1. **RiskEngine Gross Exposure Cap Rejects 99.84% of Signals:** With `starting_equity=500,000`, 6,672 of 6,683 signals were blocked by `"Maximum gross exposure would be exceeded."`. Unproven whether relaxing/tuning exposure or sizing rules would yield positive expectancy, though the 8–10 trades that did fire were net-negative across every slippage/timing regime.
2. **IPFT Rate Discrepancy:** `ipft` is flagged `UNVERIFIED` in `config/costs/nse_intraday_equity_upstox.json` (`0.000001` vs Upstox's `₹0.01/crore` or combined with NSE transaction charge); impact is tiny (`~₹0.72` per ₹7.2L turnover) and logged loudly at runtime.
3. **60 Pre-Existing Suite Failures & Dirty Registry:** Full `pytest` in the main workspace has 60 pre-existing failures in `desktop/`, `jarvis/`, `ml/`, and `trading/test_phase4_*`, plus the `.stock_bot_runtime/experiments.jsonl` collision from `task-115` (proven clean in `/tmp/stockbot_clean_clone`).
