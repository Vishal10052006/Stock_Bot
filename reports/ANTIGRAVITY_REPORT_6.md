# ANTIGRAVITY REPORT 6 — Workflow Proof-of-Work Receipts & Read-Only Telemetry

## 1. Summary
- **Branch:** `feat/workflow-proof-of-work` (branched from `feat/edge-gate-continuous-validation`). No `git add`, `git commit`, or `git push` was performed.
- **Forbidden Paths Untouched:** `execution/`, `safety/`, live-trading locks, and `memory/long_term_memory.json` were not modified.
- **Status:** **COMPLETE** (with `active_market` and `post_market` explicitly marked `NOT_INSTRUMENTED` instead of faking green).

## 2. Phase 0 Findings: Schedule-Derived Node Statuses
Before this change, all 4 nodes in `desktop/workflow_read_model.py` and the client-side fallback in `desktop/index.html` derived green (`ACTIVE`/`WORKING`/`badge_tone="green"`) from wall-clock IST schedule windows:

| Node | Previous Status Source | Schedule-Derived? | Exact Locations |
|---|---|---|---|
| `data_collecting` | Mixed: `research/checkpoints.json`, `daily_observation_status.json`, `daily_observation_telemetry.json`, `operator_snapshot.json`, **plus** `in_window` (`09:00–09:15 IST`) forcing `phase_state = "ACTIVE"`, `collecting_working = True`, and `pre_open_orchestrator = "WORKING"` | **Partially schedule-derived** | `desktop/workflow_read_model.py:113-318` (especially lines 258, 286-298) |
| `active_market` | `in_window` (`09:15–15:30 IST`) forced `phase_state = "ACTIVE"`, `is_working = True`, `badge_tone = "green"`, `stage_data_ingest` fallback `"WORKING"`, `stage_news_gate` default `"WORKING"` | **100% clock-time derived** | `desktop/workflow_read_model.py:321-496` (lines 380, 407, 451-471) |
| `post_market` | `in_window` (`15:30–16:30 IST`) forced `phase_state = "WRAPPING_UP"`, `is_working = True`, `badge_tone = "green"` | **Clock-time derived** | `desktop/workflow_read_model.py:499-621` (lines 527-544) |
| `self_learning` | `in_window` (`16:30–08:30 IST` or non-trading day) forced `phase_state = "ACTIVE"`, `is_working = True`, `badge_tone = "green"`; outside window forced `"green"` if any historical experiences/events existed | **Clock-time derived** | `desktop/workflow_read_model.py:624-845` (lines 766-779) |
| Client fallback | Synthesized green `ACTIVE`/`WORKING` nodes from local IST clock if `/api/workflow` was unavailable | **100% clock-time derived** | `desktop/index.html:8667-8789` |

## 3. Implementation Summary (Phases 1–4)
- **Phase 1 (`monitoring/receipts.py`):**
  - Implemented `NodeReceipt` (`node_id`, `run_id`, `trigger`, `state` in `SCHEDULED|RUNNING|SUCCEEDED|FAILED|SKIPPED|STALE`, `started_at`, `finished_at`, `last_heartbeat`, `expected_every`, `inputs_fingerprint`, `outputs`, `stage`, `progress`, `reason`, `error`, `recorded_at`, `prev_hash`, `record_hash`).
  - `ReceiptStore`: append-only, SHA-256 hash-chained JSONL store under `.stock_bot_runtime/receipts/<node_id>.jsonl` (or `STOCK_BOT_RUNTIME_DIR`). Detects JSON corruption and hash-chain tampering.
  - `ReceiptWriter`: `scheduled`, `start`, `heartbeat`, `progress`, `finish` (`SUCCEEDED`/`SKIPPED`), `fail`.
  - `ReceiptReader`: computes effective state (`RUNNING` without heartbeat `> 3x expected_every` -> `STALE`; `SUCCEEDED`/`SKIPPED`/`SCHEDULED` past `expected_every` -> `STALE`; missing receipts -> `SCHEDULED`, never green from clock alone; `not_instrumented` / `not_implemented` helpers).
- **Phase 2 (Worker Wiring):**
  - `edge_validation/runner.py` (`run_validation` -> `backtest_validation`: `SKIPPED` on cache hit, `start` -> `progress` per fold -> `SUCCEEDED` or `FAILED` on calendar failure)
  - `ml/prediction/inference.py` (`PredictionInferenceService.predict` -> `prediction_inference`)
  - `market/indicators/engine.py` (`IndicatorEngine.calculate` -> `feature_building`)
  - `research/live/runtime.py` (`LiveResearchRuntime.refresh_once` -> `data_collecting`)
  - `learning/autonomous_background_learner.py` (`AutonomousBackgroundLearner.run_cycle` -> `self_learning`)
  - `active_market` and `post_market` remain explicitly marked `NOT_INSTRUMENTED` in the read model.
- **Phase 3 & 4 (Read-Only UI & Model Telemetry):**
  - `monitoring/workflow_telemetry.py`: maps `EffectiveNodeStatus` to `badge_tone` (`RUNNING`/`SUCCEEDED` -> `green`, `SCHEDULED`/`SKIPPED`/`NOT_INSTRUMENTED`/`NOT_IMPLEMENTED` -> `grey`, `STALE`/`FAILED` -> `red`) and builds read-only `backtest_monitor` + `edge_status`.
  - `monitoring/model_telemetry.py`: reads local model artifacts (`data/models/live_prediction_bundle.pkl.json`, `data/models/phase9/phase9_logistic_v1_evaluation.json`), computes 40-feature `FEATURE_COLUMNS` schema hash, reports train window, fit time, refit trigger, row count, metrics, today's prediction count, last bar timestamp, feature lag, and `check_leakage_alarm()` (`preprocessor_fit_time > train_cutoff` or `preprocessor_window_end > train_cutoff`). Display-only (`retrain_supported: False`).
  - `desktop/workflow_read_model.py` & `desktop/index.html`: stripped clock-time green forcing (both server and client fallback), added `feature_building`, `prediction_inference`, `backtest_validation` nodes, Edge status badge in page header, receipt inspector fields, Backtest Monitor table, and Model Telemetry panel.

## 4. Files Changed
### New Files
- `monitoring/receipts.py`
- `monitoring/workflow_telemetry.py`
- `monitoring/model_telemetry.py`
- `tests/monitoring/test_receipts_and_workflow.py`
- `reports/ANTIGRAVITY_REPORT_6.md`

### Modified Files (`git diff --stat` vs `HEAD`)
```text
 desktop/index.html                                 | 5436 +++++++++++++++++++-
 desktop/workflow_read_model.py                     |  115 +-
 learning/autonomous_background_learner.py          |  171 +-
 market/indicators/engine.py                        |   27 +
 ml/prediction/inference.py                         |   68 +-
 research/live/runtime.py                           |   35 +
 tests/desktop/test_workflow_dashboard.py           |   57 +-
```
*(Note: `edge_validation/runner.py` is currently untracked alongside the rest of `edge_validation/` from the prior branch state, and was also updated to emit `backtest_validation` receipts.)*

## 5. Raw Evidence & Test Results

### Targeted Suite (`tests/monitoring/` + `tests/edge_validation/`)
```text
$ .venv/bin/pytest tests/monitoring/ tests/edge_validation/ -q
...............................................................          [100%]
63 passed in 4.18s
```

### Full Suite (`pytest -q`) Comparison
- **Baseline (`feat/edge-gate-continuous-validation`):** `60 failed, 5630 passed, 2 deselected, 99 warnings in 1236.39s (0:20:36)`
- **Final (`feat/workflow-proof-of-work`):** `60 failed, 5643 passed, 2 deselected, 99 warnings in 1228.05s (0:20:28)`
  - Net change: **+13 passing tests, 0 new failures**.

### Read-Model Snapshot Verification
```json
{
  "edge_status": {
    "state": "UNVALIDATED",
    "validation_run_id": null,
    "valid_as_of": null,
    "reason": "No validation runs recorded.",
    "failing_rules": [
      "min_entries",
      "min_days",
      "ci_lower_gt_zero",
      "positive_fold_fraction",
      "beats_null"
    ],
    "rules_version": "edge_gate_rules_v1"
  },
  "nodes": [
    {"id": "data_collecting", "effective_state": "RUNNING", "badge_tone": "green", "is_active": true},
    {"id": "active_market", "effective_state": "NOT_INSTRUMENTED", "badge_tone": "grey", "is_active": false},
    {"id": "post_market", "effective_state": "NOT_INSTRUMENTED", "badge_tone": "grey", "is_active": false},
    {"id": "self_learning", "effective_state": "SCHEDULED", "badge_tone": "grey", "is_active": false},
    {"id": "feature_building", "effective_state": "SUCCEEDED", "badge_tone": "green", "is_active": true},
    {"id": "prediction_inference", "effective_state": "SCHEDULED", "badge_tone": "grey", "is_active": false},
    {"id": "backtest_validation", "effective_state": "SCHEDULED", "badge_tone": "grey", "is_active": false}
  ]
}
```

## 6. Risks & Anything Unproven
1. **`active_market` and `post_market` remain `NOT_INSTRUMENTED`:** Composite orchestration loops in `daily_scheduler.py` / `maahi/lifecycle.py` were not wired; they explicitly show `NOT_INSTRUMENTED` (grey) instead of fake green.
2. **Pre-existing weekend date quirk in `tests/desktop/test_workflow_dashboard.py::test_legacy_desktop_apps_and_workflow_http_endpoint`:** Fails on Sundays (`2026-12-20`) because `/api/workflow?sim_time=09:05` checks `NSETradingCalendar` for the current date and falls back to `self_learning` on non-trading days (this was already present in the Phase 0 `tests/desktop/` baseline).
3. **Browser visual rendering:** No headless Chrome screenshot was captured in the sandbox; UI rendering was verified via Python read-model snapshots, HTTP endpoint tests, and DOM/JS string assertions in `desktop/index.html`.
4. **Live PSI drift & probability distribution:** `monitoring/model_telemetry.py` surfaces `per_feature_psi_drift` and `probability_distribution` from model metadata when present; live runtime drift population from `ml/prediction/feature_drift.py` is not yet wired into a persistent runtime artifact.
