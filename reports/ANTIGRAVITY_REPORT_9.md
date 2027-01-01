# ANTIGRAVITY REPORT 9 — Server Learner Guard, Receipt Writer, 900s Interval & Non-Trading-Day IDLE

## 1. Summary
- **Branch:** `feat/server-learner-guard-and-receipt-writer` (no `git add`, `git commit`, or `git push`).
- **Forbidden Paths Untouched:** `execution/`, `safety/`, live locks, and `memory/long_term_memory.json` were not touched.
- **Systemd Cleanup:** Executed `systemctl --user disable --now stock-bot-autonomous-learning.service` (after inspecting `ExecStart` and `Environment`).

---

## 2. Changes Implemented (Items 1–4)

### 1. `desktop/server.py` — `STOCK_BOT_SERVER_LEARNER` Guard (Minimal Diff Only)
- Gated `autonomous_learner.start_background_loop(interval_seconds=900.0, run_immediately=True)` behind `STOCK_BOT_SERVER_LEARNER=1` (default OFF).
- Added startup logging for both `STOCK_BOT_SERVER_LEARNER=1` (enabled) and `STOCK_BOT_SERVER_LEARNER=0` (disabled).
- Kept `autonomous_learner` wired into `create_desktop_server(...)` so `/api/autonomous-learning/run` remains available for manual use.

**Exact diff of this change in `desktop/server.py`:**
```diff
+
+    _srv_logger = _logging.getLogger("desktop.server")
     autonomous_learner = AutonomousBackgroundLearner()
-    autonomous_learner.start_background_loop(interval_seconds=900.0, run_immediately=True)
+    if os.environ.get("STOCK_BOT_SERVER_LEARNER", "0").strip().lower() in ("1", "true", "yes"):
+        _srv_logger.info(
+            "STOCK_BOT_SERVER_LEARNER=1: starting in-process AutonomousBackgroundLearner loop (interval=900s)."
+        )
+        autonomous_learner.start_background_loop(interval_seconds=900.0, run_immediately=True)
+    else:
+        _srv_logger.info(
+            "STOCK_BOT_SERVER_LEARNER=0 (default): in-process AutonomousBackgroundLearner loop DISABLED; manual /api/autonomous-learning/run remains available."
+        )
```

### 2. `NodeReceipt.writer` (`process_name`, `pid`, `hostname`)
- Added `writer: dict[str, Any]` (`default_writer_info()` -> `process_name`, `pid`, `hostname`) to `NodeReceipt` and `EffectiveNodeStatus` in `monitoring/receipts.py` (included in `canonical_payload()` hash and backward-compatible in `from_dict()`).
- Exposed `writer` in `monitoring/workflow_telemetry.py::format_receipt_inspector()` and rendered `Writer: <process_name> (pid <pid>@<hostname>)` in the Node Inspector in `desktop/index.html`.

### 3. `self_learning` `expected_every = 900.0` s
- Updated `learning/autonomous_background_learner.py::AutonomousBackgroundLearner.run_cycle()` receipt emission from `expected_every=3600.0` to `expected_every=900.0` (matching the daemon interval).

### 4. Non-Trading-Day `IDLE` (Grey) for Trading-Day-Only Nodes
- Added `TRADING_DAY_ONLY_NODES = frozenset({"data_collecting", "feature_building", "prediction_inference"})` and `is_trading_day: bool | None = None` to `monitoring/receipts.py::ReceiptReader.effective_status()`.
- Updated `desktop/workflow_read_model.py` to pass `is_trading_day=is_trading_day` (from `NSETradingCalendar`) to `effective_status()` for `data_collecting`, `feature_building`, and `prediction_inference`.
- When `is_trading_day is False`, those nodes report `effective_state = "IDLE"` (`badge_tone = "grey"`, `is_active = False`, reason `"Not expected today (non-trading day per NSETradingCalendar)"`), never turning green from schedule and never falsely turning red `STALE` on weekends/holidays.

---

## 3. Test Results (Item 5)

### Targeted Tests (Passed)
```text
$ .venv/bin/pytest tests/test_server_learner_and_receipt_writer.py tests/monitoring/test_receipts_and_workflow.py tests/desktop/test_workflow_dashboard.py tests/test_advisory_sizing_and_calendar_hardening.py tests/test_proof_of_work_fixes.py tests/edge_validation/ -q
...................................                                      [100%]
35 passed in 8.23s
```

### Full Pytest Suite Status
- **Full `pytest -q` (`task-1036`):** **HUNG** at `tests/trading/test_microstructure_engine.py::test_absorption_and_nonblocking_registry` (an untracked file not created by this task) and was killed after 6 hours. Full-suite regression comparison against the 59–60 pre-existing failures is therefore **incomplete** for this run.

---

## 4. Risks & Anything Unproven
1. **Untracked `tests/trading/test_microstructure_engine.py` Hang:** Because the full `pytest -q` run hung inside `tests/trading/test_microstructure_engine.py::test_absorption_and_nonblocking_registry` and had to be terminated after 6 hours, tests collected after that file were not executed in this run.
2. **Pre-existing Uncommitted Changes in `desktop/server.py`:** `desktop/server.py` continues to hold pre-existing uncommitted work from prior sessions; only the `STOCK_BOT_SERVER_LEARNER` guard around line 5427 was added in this task.
3. **Host `desktop.server` Restart Required:** Any already-running `desktop.server` process on the host will continue using the old code until restarted with `STOCK_BOT_SERVER_LEARNER=0` (default).
