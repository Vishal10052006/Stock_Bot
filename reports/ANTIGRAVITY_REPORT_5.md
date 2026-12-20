# Antigravity Report 5 — Edge Gate Continuous Validation

**Branch:** `feat/edge-gate-continuous-validation` (branched from `feat/realistic-costs-slippage-crosscheck`)  
**Date:** 2026-12-20  
**Status:** Complete (no `git add`/`commit`/`push` performed per instruction)

---

## 1. Phase 0 Plan Summary

- **Startup hook location:** `edge_validation/startup.py::startup_edge_validation` wired via `AutomationOrchestrator.startup_edge_gate` (`automation/orchestrator.py`). Loads the last `EdgeStatus` immediately from `.stock_bot_runtime/edge_validation/` and spawns `python -m edge_validation run ...` in a separate background process (`subprocess.Popen`, `start_new_session=True`) with `--timeout`, skipping on fingerprint cache hit and deferring during NSE market hours (`09:15–15:30 IST`).
- **How background jobs run today:** Cooperative `Scheduler` registry (`automation/scheduler.py`), standalone daemon/scheduler scripts (`scripts/run_daily_observation_scheduler.py`, `scripts/run_autonomous_learning_daemon.py`), and `BaseWorker` adapters (`workers/`).
- **Where recommendations are produced:** `trading/recommendation/service.py::LiveRecommendationService` producing immutable `RecommendationRecord` instances (`trading/recommendation/models.py`), and read-only operator snapshots in `monitoring/operator_snapshot.py::OperatorSnapshotWriter`.
- **Untouched protected areas:** `execution/`, `safety/`, `desktop/`, `dashboard/`, `screen_observer/`, frozen datasets, and `memory/long_term_memory.json`.

---

## 2. Files Changed & Created

### Modified Files (`git diff --stat`)
```text
 TRADING_SPECIFICATION.md          | 24 ++++++++++++++++++++++++
 automation/orchestrator.py        | 20 ++++++++++++++++++++
 monitoring/operator_snapshot.py   |  2 ++
 trading/recommendation/models.py  | 10 +++++++---
 trading/recommendation/service.py | 39 +++++++++++++++++++++++++++++++++------
 5 files changed, 86 insertions(+), 9 deletions(-)
```

### New Files
- `config/edge_gate_rules_v1.json` (`PROPOSED`, not frozen; logs version on load)
- `edge_validation/__init__.py`
- `edge_validation/models.py` (`EdgeState`, `GateRules`, `ValidationRun`, `EdgeStatus`)
- `edge_validation/fingerprint.py` (`dataset_content_hash`, `current_git_commit`, `compute_validation_fingerprint`)
- `edge_validation/store.py` (`EdgeValidationStore` — append-only content-hashed JSONL + parquet under `.stock_bot_runtime/edge_validation/`)
- `edge_validation/calendar_check.py` (`check_market_data_integrity` — completed sessions, 5m calendar gaps, volume, UTC bar-open convention)
- `edge_validation/runner.py` (`run_validation` — frozen policy, `NEXT_BAR_OPEN`/`DELAY_N_BARS`, entries counted as entries, day-clustered bootstrap 95% CI, seeded random-entry null control)
- `edge_validation/gate.py` (`EdgeGate.status` — `UNVALIDATED`, `CANDIDATE`, `VALIDATED`, `DEGRADED`, `SUSPENDED`, `STALE`, fail-closed, Phase A capped at `CANDIDATE`)
- `edge_validation/startup.py` (`startup_edge_validation` — non-blocking, cache-aware, market-hours deferral)
- `edge_validation/__main__.py` (`python -m edge_validation {run|status}`)
- `tests/edge_validation/test_edge_gate.py` (9 tests)
- `reports/ANTIGRAVITY_REPORT_5.md`

---

## 3. First Real Status Output (2022–2026 5m Dataset)

### 3A. Strict Default Run (Fail-Closed Calendar Integrity)
```text
$ .venv/bin/python -m edge_validation run --strategy TrendBreakoutStrategy --policy structure_atr_v1.1 --allow-internal-gaps
{
  "run": {
    "run_id": "EV-82e139c29454",
    "calendar_ok": false,
    "error": "Incomplete session(s) ending before 15:20 IST: ['2024-03-02', '2024-05-18', '2025-10-21']"
  },
  "status": {
    "strategy_id": "TrendBreakoutStrategy",
    "policy_version": "structure_atr_v1.1",
    "state": "UNVALIDATED",
    "run_id": "EV-82e139c29454",
    "valid_as_of": "2026-12-08T09:50:00+00:00",
    "rules_version": "edge_gate_rules_v1",
    "reason": "Latest run failed integrity/execution: Incomplete session(s) ending before 15:20 IST: ['2024-03-02', '2024-05-18', '2025-10-21']"
  }
}
```
The calendar check detected 3 special short NSE sessions (`2024-03-02`, `2024-05-18` Saturday live-DR sessions, `2025-10-21` Muhurat trading) and failed closed to `UNVALIDATED`.

### 3B. Run Excluding the 3 Special Short Sessions (`--exclude-incomplete-sessions`)
```json
{
  "run": {
    "run_id": "EV-f6f30a216798",
    "strategy_id": "TrendBreakoutStrategy",
    "policy_version": "structure_atr_v1.1",
    "fingerprint": "b514bf34fb38b36fd952a77badc5d10f42caa2d22c130f1b2dc654237a3fa42c",
    "created_at": "2026-12-20T04:29:31.341596+00:00",
    "data_as_of": "2026-12-08T09:50:00+00:00",
    "entries": 10,
    "days": 488,
    "net_expectancy_per_entry": -171.92936915679508,
    "ci_lower": -432.97476103849135,
    "ci_upper": 123.05347178055432,
    "positive_fold_fraction": 0.2,
    "fold_count": 5,
    "null_mean_expectancy": -164.32314904944002,
    "beats_null": false,
    "gross_pnl": 308.2223276507234,
    "total_fees": 736.46,
    "total_slippage": 1291.0560192186733,
    "net_pnl": -1719.2936915679506,
    "fill_timing_mode": "NEXT_BAR_OPEN",
    "fill_delay_bars": 0,
    "rules_version": "edge_gate_rules_v1",
    "forward_shadow_passed": false,
    "calendar_ok": true,
    "error": null
  },
  "status": {
    "strategy_id": "TrendBreakoutStrategy",
    "policy_version": "structure_atr_v1.1",
    "state": "DEGRADED",
    "run_id": "EV-f6f30a216798",
    "valid_as_of": "2026-12-08T09:50:00+00:00",
    "fingerprint": "b514bf34fb38b36fd952a77badc5d10f42caa2d22c130f1b2dc654237a3fa42c",
    "rules_version": "edge_gate_rules_v1",
    "reason": "Net expectancy per entry (-171.93) <= 0.0."
  }
}
```
**Blunt assessment:** The current baseline strategy is **`DEGRADED`** (`-₹171.93`/entry, 95% CI `[-₹432.97, +₹123.05]`, `20%` positive folds, `10` entries vs `300` required, and worse than the seeded random-entry null control `-₹164.32`). Recommendations with `EdgeGate` attached are downgraded to `RESEARCH_ONLY` with quantity and sizing omitted.

---

## 4. Test Results

- **`tests/edge_validation/`:** `9 passed in 3.10s`
- **`tests/edge_validation/` + `tests/backtesting/`:** `145 passed in 9.78s`
- **`tests/risk/` + `tests/automation/` + `tests/trading/test_recommendation_service.py`:** `112 passed in 1.68s`
- **Phase 0 Baseline (`pytest -q`):** `60 failed, 5621 passed, 2 deselected, 99 warnings in 1212.71s`
  - Pre-existing baseline failures (60): 15 Block 4/5 vs 6 governance/ledger assertions, 18 Jarvis voice/STT/HTTP/DOM contracts, 13 Desktop UI/API tests, 11 prospective observation/session count tests, and 3 universe/freshness gate tests.
- **Post-Edit Full Suite (`pytest -q`):** `60 failed, 5630 passed, 2 deselected, 99 warnings in 1236.39s (0:20:36)` — **0 new failures, +9 new tests passing** (exact same 60 pre-existing failures as baseline).

---

## 5. Risks & Anything Still Unproven

1. **Forward Shadow Gate Not Yet Implemented:** Phase A caps `EdgeGate` at `CANDIDATE`; `VALIDATED` cannot be reached until the forward shadow validation gate is built and wired.
2. **Special NSE Sessions (Muhurat / DR):** Strict `min_session_end_ist = 15:20` rejects legitimate exchange short sessions (`2024-03-02`, `2024-05-18`, `2025-10-21`) unless an official NSE holiday/short-session calendar is integrated.
3. **Unproven Strategy Viability:** No strategy in the repo currently passes the proposed Edge Gate thresholds (`DEGRADED` at `-₹171.93`/entry).
