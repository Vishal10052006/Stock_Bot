# STOCK_BOT JARVIS — PHASE 03 IMPLEMENTATION REPORT
## Human Decision Authority & Review Endpoint Integration

**Report Status:** COMPLETE & VERIFIED  
**Date:** 2026-10-25  
**Working Directory:** `/home/vishal-rajbans/STOCK_MODEL/Stock_Bot`  
**Git Branch:** `feat/module1-paper-evidence-integrity`  
**Operational Invariant:** `STOCK_BOT_LIVE_BROKER_ENABLED=false` (Strictly Locked)  
**Authority:** `OBSERVATION_ONLY` / Human Review Record Only  

---

## 1. Executive Summary

Phase 03 establishes a single, unified authority for human trading decisions by integrating the human review engine from `dashboard/server.py` directly into the unified desktop application (`desktop/server.py` and `desktop/index.html`).

Prior to Phase 03, the repository maintained two disconnected web servers:
1. `desktop/server.py` (Port 8766): Unified operator shell with assistant chat, telemetry, voice, and snapshot bridge views, but lacking operator decision controls.
2. `dashboard/server.py` (Port 8765): Dedicated V1 human-review dashboard exposing `POST /api/review` and `POST /api/outcome` connected to `.stock_bot_runtime/sessions/LOCAL-REVIEW/manual_review_journal.jsonl`.

In Phase 03, we preserved all existing contracts, reused the authoritative review implementation (`record_review`, `record_outcome`, `_final_selected_symbol`) without code duplication, wired the journal persistence and audit logging into the desktop server, added interactive operator review controls to the desktop interface, and verified complete end-to-end functionality across 92 desktop tests, 13 dashboard tests, and 7 e2e acceptance tests.

---

## 2. Preflight Findings & Baseline Inventory

### 2.1 Dependencies and Callers of Port 8765
A repository-wide audit revealed the following consumers and documentation references for port 8765:
- `deploy_local/start_dashboard.sh`: Shell launcher running `python -m dashboard.server --port 8765`.
- `deploy_local/README.md`: Local deployment guide referencing `http://127.0.0.1:8765/`.
- `docs/OPERATOR_DASHBOARD_RUNTIME.md`: Runtime instructions for the legacy review dashboard.
- `scripts/serve_operator_dashboard.py`: CLI wrapper for launching `dashboard/server.py`.
- `tests/dashboard/test_manual_review_server.py`: Comprehensive test suite verifying loopback binding, signal contract revalidation, candidate validation, and outcome tracking on `dashboard/server.py`.

### 2.2 Authoritative Journal Persistence
- Location: `.stock_bot_runtime/sessions/LOCAL-REVIEW/manual_review_journal.jsonl`
- Format: JSON Lines (JSONL), appending immutable `manual_review` and `manual_outcome` records.
- Thread Safety: Enforced by `threading.RLock()` in `ManualReviewStore`.
- Duplicate Protection: Rejects duplicate review records and forbids multiple outcomes for the same `review_id`.

---

## 3. Changes Made

### 3.1 Review Engine Integration in `desktop/server.py`
Reused authoritative functions from `dashboard.server` and `journal.manual_review`:
- **Imports Added**:
  - `record_review`, `record_outcome`, `_final_selected_symbol`, `DashboardConfigurationError` from `dashboard.server`.
  - `ManualReviewJournal`, `ManualReviewStore`, `ManualReviewAction`, `ManualOutcomeStatus`, `ManualOutcomeRecord` from `journal.manual_review`.
  - `DEFAULT_SNAPSHOT_PATH` from `desktop.snapshot_bridge`.
- **Default Persistence Constant**:
  - `DEFAULT_JOURNAL_PATH = Path(".stock_bot_runtime/sessions/LOCAL-REVIEW/manual_review_journal.jsonl")`
- **Endpoints Integrated**:
  1. `GET /api/reviews`: Returns 200 OK with `{"reviews": [...], "outcomes": [...]}` from the active journal.
  2. `POST /api/review`: Validates action (`ACCEPT` or `REJECT`), verifies that a `VALID_SETUP` candidate exists in the current snapshot, validates that the requested symbol matches the final candidate, checks expiration constraints (expired signals cannot be accepted), records the decision in the journal, emits a structured audit event (`APPROVAL_GRANTED` / `APPROVAL_REJECTED`), and returns 201 Created with `record.to_dict()`.
  3. `POST /api/outcome`: Validates required `review_id`, verifies that the review exists and has no existing outcome, validates lifecycle constraints (e.g. executed/closed outcomes require timestamps, prices, and quantities), records the manual outcome, and returns 201 Created with `outcome.to_dict()`.
- **Server Factory Update**:
  - `create_desktop_server` now accepts `journal: ManualReviewJournal | None = None` and `journal_path: Path | None = None`, defaulting gracefully to `DEFAULT_JOURNAL_PATH`.

### 3.2 Read Model Synchronization in `desktop/read_models.py`
Enhanced `build_live_review`:
- Added fallback lookup to `final_trade_setup` in raw snapshot dictionaries for `symbol`, `entry_price`, `stop_loss_price`, `target_price`, `risk_reward`, and `setup_status`.
- Guarantees that any snapshot publishing `final_trade_setup` immediately populates the review panel with complete levels and candidate status without divergence.

### 3.3 Interactive Operator Controls in `desktop/index.html`
Enhanced the **Live Market Review** tab:
1. **Human Decision Authority Card**:
   - Explicitly displays Candidate Symbol and current Setup Status (`VALID_SETUP`, `OBSERVING`, etc.).
   - Displays Eligibility Status: Clearly explains whether controls are active or disabled (disabled if no `VALID_SETUP` candidate has passed all gates).
   - Optional Review Rationale input field (`#review-note`) for documenting human trade justification.
   - `[✓ ACCEPT SETUP]` button (Green accent, disabled when ineligible).
   - `[✕ REJECT SETUP]` button (Red accent, disabled when ineligible).
   - Safety Invariant Notice: Prominently warns that decisions are observation-only records that never place or modify broker orders.
2. **Review Status Feedback Banner**:
   - Real-time indicator (`#review-status-banner`) showing pending progress, success with `review_id`, or blocked reason.
   - Prevents double clicks and duplicate submissions by disabling buttons while request is in-flight.
3. **Recent Review Journal Table**:
   - Embedded audit log table (`#recent-reviews-container`) displaying the last 10 review decisions from `/api/reviews` with symbols, actions, timestamps, notes, and outcome statuses.
   - Interactive `Refresh Journal` button and automatic refresh upon tab selection or review submission.

---

## 4. Decision Authority Analysis

```
                      +---------------------------------------+
                      | Operator Browser (desktop/index.html) |
                      +---------------------------------------+
                                          |
                              POST /api/review [ACCEPT/REJECT]
                                          |
                                          v
                      +---------------------------------------+
                      |   Desktop Handler (desktop/server.py)  |
                      +---------------------------------------+
                                          |
                        Validates: Local loopback (127.0.0.1)
                        Validates: Payload JSON, Size <= 64KB
                        Validates: Action in {ACCEPT, REJECT}
                                          |
                                          v
                      +---------------------------------------+
                      |   Authoritative Review Engine         |
                      |   (dashboard.server.record_review)     |
                      +---------------------------------------+
                                          |
                        Check 1: Snapshot file exists & valid JSON
                        Check 2: Final candidate status == VALID_SETUP
                        Check 3: Requested symbol == Final candidate
                        Check 4: Signal contract symbol matches
                        Check 5: ACCEPT blocked if signal is expired
                                          |
                                          +-----------------------------+
                                          |                             |
                                          v                             v
                      +---------------------------------+  +-------------------------------+
                      |   ManualReviewJournal           |  | Structured Audit Trail        |
                      |   (manual_review_journal.jsonl) |  | (APPROVAL_GRANTED / REJECTED) |
                      |   - Thread-safe RLock append    |  | - Live broker: LOCKED         |
                      |   - Rejects duplicate review    |  | - Zero broker orders emitted  |
                      |   - One outcome per review      |  +-------------------------------+
                      +---------------------------------+
```

### Invariant Preservation
- **No Broker Order Authority**: ACCEPT merely records the operator's subjective concurrence with the V1 model setup into the journal. Neither the desktop server nor the review engine possesses any broker socket, credentials, or execution bindings.
- **Fail-Closed Candidate Locking**: A human cannot review an arbitrary stock symbol. Only the single candidate whose setup status is `VALID_SETUP` in the snapshot can be accepted or rejected. Any attempt to review any other symbol is rejected with HTTP 400 (`"... is not the final selected candidate"`).
- **Expiration Protection**: Signals whose `valid_until` timestamp has elapsed cannot be accepted under any circumstances.

---

## 5. Security & Safety Verification

1. **Loopback Binding**:
   - `_validate_loopback_host` strictly enforces binding to `127.0.0.1`, `::1`, or `localhost`. Non-loopback addresses (e.g. `0.0.0.0`, `192.168.x.x`) fail immediately on startup.
2. **Payload Protection**:
   - Payload sizes strictly bounded to $\le 64\text{ KB}$ and message lengths $\le 2000$ characters.
   - Input fields sanitized; malformed JSON returns 400 Bad Request.
3. **Audit Trail Logging**:
   - Every review decision is recorded to `JarvisOrchestrator._audit_log` with event type `APPROVAL_GRANTED` (for ACCEPT) or `APPROVAL_REJECTED` (for REJECT), including `signal_id`, `review_id`, `timestamp`, and `live_broker_locked: True`.
4. **Idempotency & Duplicate Rejection**:
   - Resubmitting an outcome for the same `review_id` raises a duplicate error from `ManualReviewStore` and returns 400 Bad Request.
   - Submitting an outcome for an unknown `review_id` returns 400 Bad Request.

---

## 6. Port 8765 Secondary Server Deprecation Cutover Plan

### Current Status
In accordance with prompt instructions, **`dashboard/server.py` on port 8765 was NOT removed or stopped in Phase 03**. It remains fully functional and accessible for any legacy background processes or scripts.

### Deprecation & Cutover Roadmap
1. **Phase 03 (Current)**: Dual-run capability. Desktop server (port 8766) hosts the authoritative review endpoints; `dashboard/server.py` (port 8765) continues running against the shared journal `.stock_bot_runtime/sessions/LOCAL-REVIEW/manual_review_journal.jsonl`.
2. **Phase 04**: Update `deploy_local/start_dashboard.sh` and `scripts/serve_operator_dashboard.py` to point to port 8766. Add a 301/307 redirect handler or proxy in `dashboard/server.py` forwarding incoming requests to port 8766.
3. **Phase 05**: Once all deployment harnesses and external callers are certified against port 8766, cleanly archive `dashboard/server.py` into `legacy/` or retire it permanently.

---

## 7. Test Evidence

### 7.1 New Integration Test Suite (`tests/desktop/test_review_integration.py`)
```bash
./.venv/bin/pytest tests/desktop/test_review_integration.py -v
```
**Results: 10/10 Passed (100%)**
- `test_01_valid_accept_setup_records_complete_decision_and_audit` PASSED
- `test_02_valid_reject_setup_records_rejection` PASSED
- `test_03_missing_setup_or_non_final_candidate_fails_closed` PASSED
- `test_04_expired_signal_rejects_accept_but_allows_reject` PASSED
- `test_05_outcome_recording_lifecycle` PASSED
- `test_06_duplicate_outcome_rejected` PASSED
- `test_07_malformed_and_missing_payloads_fail_closed` PASSED
- `test_08_broker_locks_and_observation_authority_preserved` PASSED
- `test_09_existing_endpoints_continue_working` PASSED
- `test_10_desktop_html_contains_review_controls_and_safety_notice` PASSED

### 7.2 Full Desktop Test Suite
```bash
./.venv/bin/pytest tests/desktop/ -v
```
**Results: 92/92 Passed (100%)**

### 7.3 Dashboard Regression Test Suite
```bash
./.venv/bin/pytest tests/dashboard/ -v
```
**Results: 13/13 Passed (100%)**

### 7.4 Roadmap End-to-End Acceptance Suite
```bash
./.venv/bin/pytest tests/integration/test_roadmap_e2e_acceptance.py -v
```
**Results: 7/7 Passed (100%)**

---

## 8. Recommended Next Task for Phase 04

Based on verified codebase evidence, the single highest-priority next task is:
**Phase 04: Voice Session Physical Mic Wiring & Push-to-Talk Stream Audio Pipeline**.

### Rationale
- The review endpoints and snapshot bridge are now fully integrated and tested in the desktop shell.
- Modules A03 (STT) and A04 (TTS) currently use mock engines or in-memory WAV buffers during automated tests.
- In `desktop/index.html`, the voice `[🎤 Record]` button currently lacks streaming integration to the workstation microphone via Web Audio API / PyAudio.
- Wiring physical audio input with confirmation gating will complete the multimodal capabilities of Module A03/A04 on the desktop shell.

