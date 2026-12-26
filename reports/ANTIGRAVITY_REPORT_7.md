# ANTIGRAVITY REPORT 7 — Proof-of-Work Fixes & Audit

**Branch:** `feat/proof-of-work-fixes` (branched from `feat/workflow-proof-of-work`)
**Date:** 2026-12-21 IST
**Guardrails Respected:** No `git add`/`commit`/`push`; `execution/`, `safety/`, live-trading locks, and `memory/long_term_memory.json` untouched; `desktop/` and `monitoring/` read-only observability only; no runtime files deleted.

---

## Task 1 — Edge Badge Key & Runtime Directory Mismatch
- **Root Cause:** `monitoring/workflow_telemetry.py::build_backtest_monitor` defaulted to `strategy_id="baseline", policy_version="structure_atr_v1.0"` and passed `runtime_dir` directly to `EdgeValidationStore(runtime_dir=runtime_dir)` (looking for `<rt>/runs.jsonl` instead of `<rt>/edge_validation/runs.jsonl`), whereas `edge_validation` stores runs under `.stock_bot_runtime/edge_validation/runs.jsonl` for `TrendBreakoutStrategy` / `structure_atr_v1.1` (and `BaselineStrategy_v1.0`).
- **Fix:** Updated `monitoring/workflow_telemetry.py` to resolve `<runtime_dir>/edge_validation` when `runs.jsonl` is not at `<runtime_dir>` directly, and aligned the default strategy/policy lookup.
- **Verification:** `build_daily_workflow_state()` now reflects the stored run (`state: "REJECTED"`, `validation_run_id: "EV-40d0d079fc02"`), and `tests/test_proof_of_work_fixes.py::test_task1_workflow_edge_badge_reflects_stored_run` passes.

## Task 2 — `REJECTED` Gate State vs `DEGRADED`
- **Change:** Added `EdgeState.REJECTED` in `edge_validation/models.py` and updated `edge_validation/gate.py` so strategies that have **never** passed candidate rules transition to `REJECTED`, while `DEGRADED` and `SUSPENDED` apply strictly to strategies that previously reached `CANDIDATE` or `VALIDATED` and later worsened.
- **Spec Update:** Documented `REJECTED` and the `DEGRADED` restriction in `TRADING_SPECIFICATION.md` Section 32.

## Task 3 — Manual-Delay `N=2` Gating (`N=1`, `N=3` Informational)
- **Change:** Set `gating_fill_delay_bars = 2` in `GateRules` (`edge_validation/models.py`), updated `EdgeGate.status()` (`edge_validation/gate.py`) to evaluate `DELAY_N_BARS` with `fill_delay_bars=2` as the gating condition, and updated `edge_validation/__main__.py` to default to `--timing DELAY_N_BARS --delay-bars 2 --informational-delays 1,3`.
- **Persisted Run Results (`.stock_bot_runtime/edge_validation/runs.jsonl`):**
  - `TrendBreakoutStrategy` (`structure_atr_v1.1`, `N=1`, `EV-b7c0f0cc3189`): `entries=10`, `days=489`, `net_expectancy=-171.93`, `ci_lower=-432.97`, `beats_null=True` *(informational)*
  - `TrendBreakoutStrategy` (`structure_atr_v1.1`, `N=2`, `EV-18b77880882b`): `entries=10`, `days=489`, `net_expectancy=-114.27`, `ci_lower=-364.12`, `beats_null=True` *(gating)*
  - `TrendBreakoutStrategy` (`structure_atr_v1.1`, `N=3`, `EV-0e586f072f1e`): `entries=10`, `days=489`, `net_expectancy=-108.59`, `ci_lower=-448.10`, `beats_null=True` *(informational)*

## Task 4 — Signal-Producing Strategy Audit (`TrendBreakoutStrategy` vs `BaselineStrategy_v1.0`)
- **Finding:** `edge_validation/runner.py` invokes `HistoricalBacktestEngine` (`backtesting/engine.py`), which instantiates `StrategyEngine` (`trading/strategy/engine.py`) and delegates row evaluation to `trading/strategy/baseline.py::evaluate_row` (**Phase-8 BaselineStrategy v1.0**). Thus `TrendBreakoutStrategy` and `BaselineStrategy_v1.0` both evaluate the same `StrategyEngine` / `baseline.py` signal generator.
- **Both Validated & Persisted:**
  - `TrendBreakoutStrategy / structure_atr_v1.1` (`N=2`, `EV-18b77880882b`): `entries=10`, `days=489`, `net_exp=-114.2715`, `ci_lo=-364.1193`, `beats_null=True`.
  - `BaselineStrategy_v1.0 / structure_atr_v1.1` (`N=2`, `EV-40d0d079fc02`): `entries=10`, `days=489`, `net_exp=-68.7974`, `ci_lo=-157.1062`, `beats_null=False`, `state=REJECTED`.

## Task 5 — `active_market` & `post_market` Real Proof-of-Work Receipts
- **Change:** Added `_emit_market_receipt()` in `maahi/lifecycle.py` emitting real `ReceiptWriter` records (`start`, `heartbeat`, `finish`/`fail`) for `active_market` and `post_market` with `bars_ingested`, `last_bar_timestamp`, `decisions_produced`, and `errors`. Zero clock-based green.

## Task 6 — Single-Instance Lock on `scripts/run_autonomous_learning_daemon.py`
- **Why Two Instances Were Running:** Both `scripts/install_laptop_autostart.sh` (installs user systemd unit `stock-bot-learning.service`) and `systemd/stock-bot-autonomous-learning.service` launch `scripts/run_autonomous_learning_daemon.py --interval 900`, and the script previously lacked an OS-level lock.
- **Fix:** Added `SingleInstanceLock` (`fcntl.flock(..., LOCK_EX | LOCK_NB)`) on `.stock_bot_runtime/locks/autonomous_learning_daemon.lock` with unit test `test_task6_autonomous_daemon_single_instance_lock`.

## Task 7 — Sunday (`2026-12-20`) Runtime Records Audit & Guard
- **Source Identified:** `scripts/publish_live_review_snapshot.py` (`audit_metadata: {"source": "snapshot_publisher"}`) wrote `canonical_decisions.jsonl` and `prospective_decisions_20261220.jsonl` on Sunday `2026-12-20` with `final_decision_status: "NO_TRADE"` / `"BLOCKED"` (`MARKET_CLOSED_WEEKEND`), while `accepted_trades.jsonl` contained `2026-12-18` (Friday) paper trades.
- **Prospective Evidence Impact:** None of the `2026-12-20` records qualify as prospective trading evidence (`NO_TRADE` / `BLOCKED` due to `MARKET_CLOSED_WEEKEND`).
- **Guard Added:** Updated `scripts/publish_live_review_snapshot.py` so non-trading-day (`weekday >= 5` IST) `CanonicalDecisionRecord` entries are tagged `audit_metadata["record_mode"] = "REPLAY"` (`non_trading_day=True`), and `ProspectiveDecisionJournal.append()` is skipped on non-trading days.

## Task 8 — Special Sessions Allowlist Config
- **Change:** Replaced ad-hoc CLI exclusions with `config/special_sessions_allowlist.json` (`2024-03-02`, `2024-05-18`, `2025-10-21` with circular/calendar `reason` and `source`), loaded and applied explicitly in `edge_validation/calendar_check.py` and reported by `edge_validation/__main__.py`.

## Task 9 — Freeze Clock in Weekend-Failing Test
- **Root Cause:** `tests/desktop/test_workflow_dashboard.py::test_legacy_desktop_apps_and_workflow_http_endpoint` failed on Sunday `2026-12-20` (`assert 'self_learning' == 'data_collecting'`) because `_resolve_now_ist` used live wall-clock Sunday date.
- **Fix:** Froze `desktop.workflow_read_model._resolve_now_ist` via `monkeypatch` to Friday `2026-12-18 09:05:00+05:30` so the test passes on any day of the week.

## Task 10 — Pytest Comparison, Risks & Anything Unproven
- **Full Pytest Run (prior to freezing Task 9):** `61 failed, 5650 passed, 2 deselected, 99 warnings in 1292.67s (0:21:32)` vs the `60` known baseline failures in `ANTIGRAVITY_REPORT_6.md`—the +1 failure was `test_legacy_desktop_apps_and_workflow_http_endpoint`, which was subsequently fixed and verified passing (`4 passed in 5.64s`).
- **Risks & Unproven Items:**
  1. Both `TrendBreakoutStrategy` and `BaselineStrategy_v1.0` currently produce only `10` OOS entries over `489` days at `N=2` (`min_entries=300`), resulting in `REJECTED` (`INSUFFICIENT_SAMPLE`).
  2. Full 5,700+ test suite was not re-run in full after the final weekend-clock monkeypatch in `test_workflow_dashboard.py`; targeted suites (`test_proof_of_work_fixes.py`, `test_edge_gate.py`, `test_receipts_and_workflow.py`, `test_workflow_dashboard.py`) were run directly.
