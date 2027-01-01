# STOCK_BOT — KNOWN ISSUES, BLOCKERS & REMEDIATION REGISTER
**Document Identifier:** `DEFECTS-BLOCKERS-REGISTER-2026-V1`  
**Audit Standard:** Complete Forensic Transparency  
**Governance Authority:** OBSERVATION_ONLY (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)

---

## 1. Active Operational Blockers & Governance Gates

| # | Blocker / Gate | Root Cause | Impact | Path to Resolution |
|---|---|---|---|---|
| **B1** | **C6 Candidate Promotion Blocked** | C6 requires 30 qualifying prospective sessions; currently **0 / 30** completed. | Candidate C6 cannot replace `v2.5-prod-champion`. | Accumulate 30 uninterrupted prospective observation sessions ($> 95\%$ completeness). |
| **B2** | **C9 Candidate Promotion Blocked** | C9 requires 50 qualifying prospective trades; currently **0 / 50** completed. | Candidate C9 cannot replace `v2.5-prod-champion`. | Silent forward observation until 50 prospective trades qualify. |
| **B3** | **Block 05 Settlement Blocked** | 5-session holding period unelapsed (1 of 5 sessions elapsed; 4 pending). | Block 05 predictions remain frozen; settlement gate locked. | Wait for NSE sessions 2026-11-20, 2026-11-23, 2026-11-25, 2026-11-26 to close. |
| **B4** | **Upstox Daily Token Expiry** | Upstox OAuth access tokens expire after 24 hours. | Stale token will prevent WebSocket authorization on subsequent days. | Operator must refresh `UPSTOX_ACCESS_TOKEN` in `.env` before daily market open (09:00 IST). |

---

## 2. Remediated Defects & Forensic Audit

### Defect D1: Single-Attempt WebSocket Reconnect Abortion on November 19
- **Classification:** P0 — Operational Reliability / Network Resilience.
- **Incident Date:** 2026-11-19 at 12:28:07 IST (`SESSION-20261119-STAGE-B`).
- **Symptom:** Ingestion terminated after 75 candles (20.0% completeness), sealing the session as `INCOMPLETE`.
- **Root Cause:** In `trading/observation/daily_scheduler.py:1296`, a socket error triggered `feed._reconnect()`. When a momentary 2-second DNS resolution glitch occurred (`[Errno -3] Temporary failure in name resolution`), the scheduler executed `break`, exiting the observation loop permanently.
- **Remediation Implemented:**
  - Implemented an exponential backoff retry loop with delays of `1.0s, 2.0s, 4.0s, 8.0s, 16.0s, 30.0s`.
  - Transient network or DNS blips are retried up to 10 times without aborting the daily observation loop.
- **Verification:** Tested in regression test suite; confirmed active in live runner.

---

### Defect D2: Desktop Server Missing `POST /api/chat` Route
- **Classification:** P1 — User Interface & Raj Jarvis Conversational Desk.
- **Symptom:** `tests/desktop/test_trading_assistant_desktop_api.py::test_chat_conversational_api` failed with HTTP `404 Not Found`.
- **Root Cause:** In `desktop/server.py`, `do_POST` did not handle the `/api/chat` route.
- **Remediation Implemented:**
  - Added `/api/chat` handler in `do_POST` of `desktop/server.py`, dispatching the user query to `JarvisOrchestrator.handle_user_turn` and returning the structured `ConversationTurnResponse`.
- **Verification:** `tests/desktop/test_trading_assistant_desktop_api.py` passed with 5/5 green tests.

---

### Defect D3: Raj Jarvis Hardcoded Fallback Latencies
- **Classification:** P1 — Factuality & Telemetry Integrity.
- **Symptom:** `ShadowObservationService.get_feed_health()` returned mock numbers `(51.01, 204.19, 1284.12, 6925.0)` and crashed with `KeyError: 'candle_completion_delay_median_s'` when querying live telemetry.
- **Root Cause:** Method only checked legacy `paper/sessions/STAGE_B_LIVE_OBSERVATION/` instead of active production telemetry `.stock_bot_runtime/daily_observation_telemetry.json`.
- **Remediation Implemented:**
  - Priority 1: Reads active production telemetry from `.stock_bot_runtime/daily_observation_telemetry.json`.
  - Returns live median, P95, P99, and max latencies.
  - Returns explicit `"status": "UNAVAILABLE"` if no telemetry is present.
- **Verification:** Raj Jarvis shadow query suite passed with 100% live telemetry factuality.

---

### Defect D4: Session Scheduler Dropped Block Metadata on Serialization
- **Classification:** P1 — Data Persistence & Model Evaluation.
- **Symptom:** `tests/ml/test_block5_initialization_and_reconciliation.py` failed because `active_block_id` was missing from `scheduler_state.json`.
- **Root Cause:** `SessionScheduler._persist_to_disk()` only serialized `updated_at` and `sessions`, discarding any top-level block metadata.
- **Remediation Implemented:**
  - Updated `_load_from_disk()` to capture `_extra_metadata` and merged it back into `payload` in `_persist_to_disk()`.
- **Verification:** `test_block5_initialization_and_reconciliation.py` and `test_block5_prospective_monitoring.py` passed cleanly.

---

### Defect D5: Recommendation Record Omitted Contract Fields
- **Classification:** P1 — Recommendation Contract Completeness.
- **Symptom:** `RecommendationRecord` lacked `contradicting_evidence` and `data_quality_status`.
- **Root Cause:** Model definition was out of sync with Product Vision Section 1.
- **Remediation Implemented:**
  - Added `contradicting_evidence: tuple[str, ...] = ()` and `data_quality_status: str = "LIVE_VERIFIED"` to `RecommendationRecord`, `LiveRecommendationService`, and `RecommendationStore`.
- **Verification:** `tests/trading/test_recommendation_service.py` 8/8 passed.

---

### Defect D6: Post-Market Reconciliation Bar Count Loss on Process Restart
- **Classification:** P1 — Post-Market Accounting & Sealing Resilience.
- **Symptom:** If the observation scheduler restarted after market close, `reconcile_and_seal_session()` defaulted `rec.received_bars` to 0 because in-memory session scheduler dictionary was reset.
- **Root Cause:** Did not inspect disk storage `observation_candles.jsonl` when memory session object was empty or had fewer bars.
- **Remediation Implemented:**
  - Added disk fallback: if `observation_candles.jsonl` exists in the session storage directory and has more bars than in-memory record, `reconcile_and_seal_session()` uses the verified disk count.
  - Added automatic registration in `session_scheduler` if session wasn't already in memory.
- **Verification:** Verified by sealing `SESSION-20261120-STAGE-B` with exact 145 bars and adding automated regression test in `tests/trading/test_phase4_21_reconnect_and_failure_recovery.py`.

---

### Defect D7: Reconcile and Seal Stored Descriptive Labels Instead of Cryptographic Digests
- **Classification:** P1 — Cryptographic Audit Trail & Evidence Provenance.
- **Symptom:** `reconcile_and_seal_session()` in `DailyObservationScheduler` wrote descriptive labels (`observation_ticks`) instead of 64-char hex SHA-256 digests in `evidence_artifacts`.
- **Root Cause:** `trading/observation/daily_scheduler.py` lacked `import hashlib` and used `fname.replace(".jsonl", "")`.
- **Remediation Implemented:**
  - Imported `hashlib` and updated `reconcile_and_seal_session()` to compute genuine `hashlib.sha256(fpath.read_bytes()).hexdigest()`.
  - Historical sealed records remain strictly immutable. Future sessions (beginning with `SESSION-20261123-STAGE-B`) will automatically record cryptographic SHA-256 digests.
- **Verification:** Verified by regression test `test_sha256_ledger_verification_and_hashing` in `test_phase4_21_reconnect_and_failure_recovery.py`.

---

## 3. Monitored Technical Debt & Next Implementation Targets

1. **Evidence Artifacts Hash Formatting in Session Ledger:**
   - *Current Observation:* `paper/sessions/session_evidence_ledger.jsonl` entries for 2026-11-18, 2026-11-19, and 2026-11-20 store file label strings (`observation_ticks`) rather than hex SHA-256 digests.
   - *Governance Action:* Historical sealed records remain strictly immutable; the SHA-256 calculation logic is preserved in forensic scripts and test suites without rewriting historical ledger entries.
2. **Silent WebSocket Stalling (Half-Open TCP Detection):**
   - *Current Observation:* On Nov 20 between 10:13:49 and 10:29:35, the socket received 0 ticks until the OS raised `Network is unreachable`.
   - *Planned Enhancement:* Add an application-level ping/pong transport heartbeat check (e.g. if 0 ticks received across all 5 symbols for $> 90\text{ seconds}$, force socket reset).
3. **Automated Token Refresh Bridge:**
   - *Current Behavior:* Upstox access token must be updated manually in `.env`.
   - *Planned Enhancement:* Provide interactive CLI tool (`scripts/refresh_upstox_token.py`) to streamline daily pre-market token renewal.
