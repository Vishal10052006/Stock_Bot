# STOCK_BOT JARVIS — MASTER IMPLEMENTATION ROADMAP

**Document Version:** 1.0.0 (Post-Phase 01 Architectural Audit)  
**Author:** Senior Software Architect, STOCK_BOT JARVIS  
**Date:** 2026-10-25  
**Repository:** `/home/vishal-rajbans/STOCK_MODEL/Stock_Bot`  
**Current Branch:** `feat/module1-paper-evidence-integrity`  
**HEAD Commit:** `f642594a01545ab8ed08e2692b4d49a303e93dd8`  
**Authority:** `OBSERVATION_ONLY`  
**Trading Safety Invariant:** `STOCK_BOT_LIVE_BROKER_ENABLED=false` strictly locked  
**Production Risk Policy:** `RiskConfig(allow_resize=False)` strictly frozen  

---

## 1. Executive Strategy & Reconciliation

This document defines the implementation roadmap for uniting the **Jarvis Desktop Interface** with the real **STOCK_BOT trading, research, and data backend**.

### 1.1 Reconciliation with Existing Documentation
This roadmap reconciles and builds directly upon:
1. `docs/MASTER_ROADMAP_TRACKER.md` (authoritative 35-module inventory across Groups A–H, verified at 100% code completion).
2. `docs/JARVIS_CODEBASE_AUDIT_REPORT.md` (empirical Phase 01 codebase audit).
3. `docs/H03_OPERATOR_WALKTHROUGH_REPORT.md` through `docs/H24_SPREAD_AWARE_UNIVERSE_RESEARCH_REPORT.md` (quantitative validation and candidate improvement milestones).
4. `docs/V1_MANUAL_REVIEW_DASHBOARD.md` and `docs/V1_MANUAL_DECISION_AUTHORITY.md` (human decision review contracts).

Rather than rewriting or duplicating existing foundations, this roadmap establishes a phased, non-destructive integration plan to eliminate runtime data disconnects, deprecate redundant servers, and hydrate all desktop screens from real backend sources.

---

## 2. Phase-by-Phase Implementation Plan

```
┌────────────────────────────────────────────────────────────────────────┐
│ Phase 01: Codebase Audit & Baseline Stabilization [COMPLETED]           │
└───────────────────────────────────┬────────────────────────────────────┘
                                    │
                                    ▼
┌────────────────────────────────────────────────────────────────────────┐
│ Phase 02: Desktop-to-Runtime Snapshot Bridge & Unified Composition Root│
│           (RECOMMENDED HIGHEST-PRIORITY NEXT TASK)                    │
└───────────────────────────────────┬────────────────────────────────────┘
                                    │
                  ┌─────────────────┴─────────────────┐
                  ▼                                   ▼
┌───────────────────────────────────┐   ┌──────────────────────────────────┐
│ Phase 03: Human Decision Review   │   │ Phase 04: Persistent State &     │
│           Authority Integration   │   │           Background Task Daemon │
└─────────────────┬─────────────────┘   └─────────────────┬────────────────┘
                  │                                       │
                  └─────────────────┬─────────────────────┘
                                    │
                                    ▼
┌────────────────────────────────────────────────────────────────────────┐
│ Phase 05: Historical Session Replay & Decision Timeline Hydration     │
└───────────────────────────────────┬────────────────────────────────────┘
                                    │
                                    ▼
┌────────────────────────────────────────────────────────────────────────┐
│ Phase 06: Voice & Multimodal Audio Hardware Bridge                     │
└───────────────────────────────────┬────────────────────────────────────┘
                                    │
                                    ▼
┌────────────────────────────────────────────────────────────────────────┐
│ Phase 07: Production Qualification, Security Audit & Operator Runbook │
└────────────────────────────────────────────────────────────────────────┘
```

---

### PHASE 01: Codebase Audit & Baseline Stabilization
- **Status:** `COMPLETED`
- **Prerequisites:** None.
- **Concrete Deliverables:**
  - `docs/JARVIS_CODEBASE_AUDIT_REPORT.md` — Complete empirical audit of all 17 desktop views, servers, request paths, and test suites.
  - `docs/JARVIS_MASTER_ROADMAP.md` — Authoritative phased integration roadmap.
  - Fixed greeting intent plan execution in `jarvis/core/orchestrator.py` allowing informational turns to return `SUCCESS`.
  - Verification of 488+ unit, integration, and candidate improvement tests passing cleanly.
- **Acceptance Criteria:**
  - All 17 desktop views inventoried and classified.
  - Chat execution path traced from UI to tool execution and back.
  - Broker lock (`STOCK_BOT_LIVE_BROKER_ENABLED=false`) and frozen risk policy verified.

---

### PHASE 02: Desktop-to-Runtime Snapshot Bridge & Unified Composition Root
- **Status:** `READY TO IMPLEMENT (HIGHEST PRIORITY)`
- **Goal:** Connect live runtime data from `.stock_bot_runtime/sessions/LOCAL-REVIEW/operator_snapshot.json` into `desktop/read_models.py` and `desktop/server.py`.
- **Prerequisites:** Phase 01.
- **Concrete Deliverables:**
  1. **Snapshot Deserializer in `desktop/read_models.py`:**
     - Add helper `populate_views_from_snapshot(snapshot_dict)` to parse `operator_snapshot.json` and extract:
       - `views['scanner']` -> `StockScannerPanelState` (symbols, prices, technical indicators, ranks).
       - `market` -> `MarketDashboardState` (live price, session state, freshness seconds).
       - `prediction` -> `PredictionPanelState` (predicted class, probabilities, confidence).
       - `risk` -> `RiskPanelState` (risk status, max gross exposure, circuit breaker states).
       - `views['screen_intelligence']` -> `ScreenObserverPanelState` (OCR bounding boxes, layout, confidence).
       - `v1_signal` -> `ExplanationState` (decision levels, supporting/contradicting factors).
  2. **Unified Composition in `desktop/server.py`:**
     - Update `create_desktop_server()` CLI default to pass `snapshot_path=Path(".stock_bot_runtime/sessions/LOCAL-REVIEW/operator_snapshot.json")`.
     - Use `UnifiedDesktopApplication()` instead of `JarvisDesktopApplication()` so all 17 views are enabled by default.
  3. **Automated Integration Tests:**
     - Add `tests/desktop/test_snapshot_bridge.py` verifying that when a valid `operator_snapshot.json` is supplied, all views hydrate with live data and zero `NO_DATA` states.
- **Acceptance Criteria:**
  - Navigating to **Stock Scanner** on `http://127.0.0.1:8766/` displays the actual live scanner candidate list.
  - Navigating to **Market Dashboard** displays the live benchmark and ITC prices with green freshness indicators.
  - Navigating to **Prediction**, **Risk**, and **Screen Observer** displays snapshot-sourced data.
  - Observation-only safety is preserved; zero order-routing authority added.

---

### PHASE 03: Human Decision Authority & Review Endpoint Integration
- **Status:** `PENDING PHASE 02`
- **Goal:** Unify `dashboard/server.py` review capabilities into `desktop/server.py`, deprecating the redundant port 8765 server.
- **Prerequisites:** Phase 02.
- **Concrete Deliverables:**
  1. **Review Endpoints in `desktop/server.py`:**
     - Add `POST /api/review` to record explicit `ACCEPT` or `REJECT` decisions into `ManualReviewJournal`.
     - Add `POST /api/outcome` to record operator-supplied manual trade exit metrics into `ManualReviewJournal`.
     - Reuse `record_review()` and `record_outcome()` logic directly from `journal/manual_review.py`.
  2. **Interactive Review Controls in `desktop/index.html`:**
     - In the **Live Market Review** tab, add operator action buttons:
       - `[ACCEPT SETUP]` (Green, disabled if expired or authority is violated).
       - `[REJECT SETUP]` (Red, requires reason note).
       - Status badge displaying current journal state.
  3. **Automated Review Tests:**
     - Unit test in `tests/desktop/test_review_integration.py` proving an operator review submitted on port 8766 writes an immutable entry into `manual_review_journal.jsonl`.
- **Acceptance Criteria:**
  - Operator can perform the complete V1 manual review workflow (review candidate, check 11 gates, click ACCEPT/REJECT) directly in the desktop interface.
  - `dashboard/server.py` (port 8765) is no longer required for human review.

---

### PHASE 04: Persistent State & Background Task Daemon
- **Status:** `PENDING PHASE 02`
- **Goal:** Transition runtime state from volatile `:memory:` storage to durable SQLite databases and connect background scheduler triggers.
- **Prerequisites:** Phase 02.
- **Concrete Deliverables:**
  1. **Durable Database Configuration in `desktop/server.py`:**
     - Initialize `TaskJournal` with `.stock_bot_runtime/jarvis_tasks.db`.
     - Initialize `MemoryStore` with `.stock_bot_runtime/jarvis_memory.db`.
     - Add automated directory creation and SQLite schema migration checks.
  2. **Background Task Scheduler Loop:**
     - Enable periodic background jobs (e.g. market session heartbeat every 60s, telemetry sampling, daily journal snapshot).
     - Wire scheduler alerts into `NotificationSink` so scheduled job completions appear in the **Notifications** view.
  3. **Automated Persistence Tests:**
     - Verify task and memory records survive server process restarts.
- **Acceptance Criteria:**
  - Restarting the desktop server preserves previous chat memory and task history.
  - Periodic background tasks execute without blocking the HTTP server thread.

---

### PHASE 05: Historical Session Replay & Decision Timeline Hydration
- **Status:** `PENDING PHASE 02`
- **Goal:** Bind historical cycle logs (`cycles.jsonl`) to the **Session Replay** and **Decision Timeline** views.
- **Prerequisites:** Phase 02.
- **Concrete Deliverables:**
  1. **Cycle Stream Reader in `desktop/read_models.py`:**
     - Implement bounded streaming reader for `.stock_bot_runtime/sessions/LOCAL-REVIEW/cycles.jsonl`.
     - Hydrate `build_timeline(events)` with timestamped decision entries, gate transitions, and risk checks.
  2. **Replay Controller API:**
     - Expose `GET /api/replay/events?session_id=...` and `POST /api/replay/step`.
     - Wire step/pause/resume controls in `desktop/index.html` to scrub historical cycles bar-by-bar.
  3. **Automated Replay Tests:**
     - Verify stepping through 10 historical cycles correctly updates the UI state.
- **Acceptance Criteria:**
  - **Decision Timeline** displays chronological historical decisions rather than empty states.
  - **Session Replay** stepper allows bar-by-bar retrospective analysis of past sessions.

---

### PHASE 06: Voice & Multimodal Audio Hardware Bridge
- **Status:** `PENDING PHASE 03, PHASE 04`
- **Goal:** Enable live offline speech input and output on the local Linux workstation using Faster-Whisper and Piper TTS.
- **Prerequisites:** Phase 03, Phase 04.
- **Concrete Deliverables:**
  1. **Audio Hardware Probe:**
     - Utility in `jarvis/voice/audio_capture.py` detecting ALSA/PulseAudio/PipeWire microphones.
     - Graceful fallback: If no microphone or whisper model is available, seamlessly fall back to `MockSTTEngine` without crashing.
  2. **Offline Faster-Whisper Integration:**
     - CLI flag `--enable-whisper` to load local quantized Whisper model (`tiny.en` or `base.en`) for real-time transcription.
  3. **Voice Session Push-to-Talk Gate:**
     - Maintain strict confirmation gate: Audio is transcribed, displayed for operator review in the chat input, and executed only upon explicit operator confirmation.
- **Acceptance Criteria:**
  - Spoken audio transcribed locally in $<1.5$ seconds with zero external cloud dependencies.
  - Push-to-talk safety gate prevents unintended execution.

---

### PHASE 07: Production Qualification, Security Audit & Operator Runbook
- **Status:** `PENDING PHASES 01–06`
- **Goal:** Complete end-to-end integration qualification, audit trail verification, and operator runbook documentation.
- **Prerequisites:** Phases 01–06.
- **Concrete Deliverables:**
  1. **Operator Runbook (`docs/OPERATOR_RUNBOOK.md`):**
     - Step-by-step instructions for launching the unified system, reviewing signals, performing research queries, and managing autonomy.
  2. **Full Pipeline Acceptance Suite:**
     - Consolidated acceptance test script `scripts/run_acceptance_suite.py` validating all 7 Definition-of-Done criteria.
  3. **Audit Trail Verification Certification:**
     - Automated verification script checking cryptographic hash chaining on all runtime audit logs.
- **Acceptance Criteria:**
  - 100% of test suites pass cleanly.
  - Live broker lock is verified across all code paths.
  - Full operator sign-off runbook complete.

---

## 3. Recommended Highest-Priority Next Task

### Task Title: **PHASE 02: Desktop-to-Runtime Snapshot Bridge & Unified Composition Root**

### Rationale & Empirical Justification:
1. **Zero New Subsystems Needed:** All required components (the snapshot publisher, the `operator_snapshot.json` file, the `DesktopApplication` class, and the HTML templates) already exist and are fully tested.
2. **Immediate Visible Value:** Currently, a user opening `http://127.0.0.1:8766/` sees `NO_DATA` on **Stock Scanner** and `UNKNOWN` on **Market Dashboard**. Wiring `operator_snapshot.json` immediately converts 8 dormant panels into live, real-time observation dashboards.
3. **Completely Non-Destructive & Safe:** Operates strictly within `OBSERVATION_ONLY`. No broker orders, no risk configuration changes, and no modifications to sealed research partitions.

### Implementation Checklist for Phase 02:
- [ ] Implement `populate_views_from_snapshot(snapshot_dict)` in `desktop/read_models.py`.
- [ ] Update `DesktopApplication.snapshot()` to extract scanner rows, market quotes, prediction probabilities, and risk states from the snapshot dictionary.
- [ ] Update `desktop/server.py` default CLI invocation to pass `snapshot_path=Path(".stock_bot_runtime/sessions/LOCAL-REVIEW/operator_snapshot.json")`.
- [ ] Instantiate `UnifiedDesktopApplication()` in `desktop/server.py`.
- [ ] Add unit test suite `tests/desktop/test_snapshot_bridge.py`.
- [ ] Verify test suite passes with `./.venv/bin/pytest tests/desktop/ -q`.

