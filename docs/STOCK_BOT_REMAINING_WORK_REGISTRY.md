# STOCK_BOT — AUTHORITATIVE REMAINING WORK REGISTRY
**Document Version:** `1.0.0-PROD`  
**Date:** 2026-11-23  
**Authority:** OBSERVATION_ONLY (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)  
**Standard:** Deduplicated, Single Authoritative Source of Truth for Project Completion

---

## 1. Executive Summary & Registry Architecture

This registry consolidates all open, blocked, in-progress, duplicate, and obsolete tasks across the entire STOCK_BOT repository. It supersedes all fragmented historical trackers and adheres to the non-negotiable governance invariants:
1. `v2.5-prod-champion` is locked and immutable.
2. Candidate C5 is the frozen benchmark (31 historical sessions preserved).
3. Candidate C6 requires 30 qualifying prospective sessions (currently 0/30).
4. Candidate C9 requires 50 qualifying prospective trades (currently 0/50).
5. `STOCK_BOT_LIVE_BROKER_ENABLED=false` remains physically and logically locked.
6. Zero fabrication of missing ticks, candles, or trades.

---

## 2. Authoritative Task Inventory

### TASK-OP-01: Upstox Developer App Static IP Allowlisting
- **Task ID:** `TASK-OP-01`
- **Module:** `trading/live/upstox_risk_context.py`, `trading/observation/daily_scheduler.py`
- **Priority:** **CRITICAL / BLOCKED (EXTERNAL USER ACTION REQUIRED)**
- **Current Status:** `BLOCKED`
- **Evidence Supporting Status:**
  - Upstox API returned `HTTP 401 [UDAPI1221]: The API you are trying to access is permitted only when requested from the static IP configured in your account.`
  - Preflight failed-closed at `2026-11-23T09:42:20+05:30`.
- **Actual Problem:** Upstox market data WebSocket URL cannot be obtained via `GET /v3/feed/market-data-feed/authorize` because the client egress IP does not match the registered static IP allowlist on the Upstox developer portal.
- **Root Cause:** Host machine connects via a mobile carrier hotspot assigning dynamic CGNAT public IPs (`152.58.86.12`), whereas the Upstox App configuration enforces IP whitelisting.
- **Dependencies:** Manual user action in Upstox Developer Console (`https://account.upstox.com/developer/apps`).
- **Implementation Steps:**
  1. Operator must log into `https://account.upstox.com/developer/apps`.
  2. Locate the active App and check "IP Whitelist" settings.
  3. Either whitelist the current outbound IP (or disable the IP whitelist restriction if permitted for development).
  4. Run preflight probe to verify 200 OK before the next session.
- **Acceptance Criteria:** `probe_upstox_connectivity(endpoint="/v3/feed/market-data-feed/authorize")` returns `HTTP 200 OK`.
- **Test Requirements:** Offline mock test passing; live network preflight probe returns 200 OK without token exposure.
- **Documentation Requirements:** Documented in `docs/STOCK_BOT_NOVEMBER_23_OBSERVATION_AUDIT.md` and `docs/STOCK_BOT_KNOWN_ISSUES_AND_BLOCKERS.md`.

---

### TASK-OP-02: Premarket Host & System Readiness Verification Checker
- **Task ID:** `TASK-OP-02`
- **Module:** `scripts/check_premarket_readiness.py`, `trading/observation/daily_scheduler.py`
- **Priority:** **HIGH**
- **Current Status:** `IN_PROGRESS`
- **Evidence Supporting Status:** Host was powered off overnight on Nov 22 and booted late at 09:42:17 IST on Nov 23, causing the market open to be missed.
- **Actual Problem:** The operator had no automated pre-market verification script to confirm that the host was awake, DNS was resolved, Upstox API was reachable, exactly one scheduler was active, and all five instrument keys were valid before the 09:15 IST opening bell.
- **Root Cause:** Operational reliance on manual checks without a structured CLI tool returning a tri-state verdict (`READY`, `NOT_READY`, `BLOCKED`).
- **Dependencies:** None (internal implementation).
- **Implementation Steps:**
  1. Author `scripts/check_premarket_readiness.py` with standalone CLI execution.
  2. Validate 8 critical premarket invariants: Host time < 09:00 IST on trading day, singleton process flock, `STOCK_BOT_LIVE_BROKER_ENABLED=false`, DNS connectivity, Upstox API authorization, SQLite DB health, storage writability, and canonical 5-symbol universe.
  3. Output structured JSON and human-readable diagnostic report with explicit `READY`, `NOT_READY`, or `BLOCKED` status.
- **Acceptance Criteria:** Returns `READY` only when all 8 gates pass; returns `BLOCKED` if any preflight blocker exists.
- **Test Requirements:** Unit tests verifying `READY`, `NOT_READY`, and `BLOCKED` conditions under mock states.
- **Documentation Requirements:** Documented in `docs/STOCK_BOT_PRODUCTION_READINESS.md`.

---

### TASK-PRED-01: Phase 4.22 Point-in-Time Prediction Engine Integration & Parity Bridge
- **Task ID:** `TASK-PRED-01`
- **Module:** `trading/observation/authoritative_pipeline.py`, `trading/decision/canonical_pipeline.py`, `trading/monitoring/prospective_journal.py`
- **Priority:** **HIGH**
- **Current Status:** `IN_PROGRESS`
- **Evidence Supporting Status:** `AuthoritativeMarketDataPipeline._evaluate_candidate_parity()` currently records placeholder outcomes `{"is_eligible": False, "signal": "WAIT"}`.
- **Actual Problem:** Real-time completed 5-minute candles are accumulated and hashed, but are not dynamically evaluated against C5 benchmark, C6 regime filter, and C9 composite filter to generate point-in-time `CanonicalTradeDecision` records.
- **Root Cause:** Phase 4.22 integration was pending host deployment and recovery certification (Phase 4.21).
- **Dependencies:** Completed 5-minute candle aggregation and market structure service.
- **Implementation Steps:**
  1. Wire `AuthoritativeMarketDataPipeline._evaluate_candidate_parity()` to evaluate C5, C6, and C9 on closed candles.
  2. Execute causal feature extraction (VWAP, ATR, RVOL) strictly using closed candles (zero lookahead).
  3. Evaluate Strategy B / Canonical Decision Pipeline:
     - C5: Evaluated on `HDFCBANK`, `BHARTIARTL` between 10:00 and 14:30 IST.
     - C6: Inherits C5; rejects if NIFTY 50 return <= -0.25% (`BEAR_TREND`).
     - C9: Inherits C6; requires obstacle clearance $\ge 2.0R$ and entry before 13:00 IST.
  4. Generate immutable `CanonicalTradeDecision` with complete geometry (entry, stop loss, target, R:R).
  5. Record real dynamic parity in `candidate_parity_records.jsonl`.
  6. Persist immutable decisions to `.stock_bot_runtime/decisions/canonical_decisions.jsonl`.
- **Acceptance Criteria:** Parity records contain dynamic signals (`BUY`, `SHORT`, `WAIT`); zero lookahead; decisions persisted with SHA-256 integrity digests.
- **Test Requirements:** Automated tests asserting C5/C6/C9 evaluation correctness, zero lookahead on forming bars, and decision immutability.
- **Documentation Requirements:** Documented in `docs/PREDICTIVE_PERFORMANCE_VALIDATION_REPORT.md`.

---

### TASK-AUDIT-01: November 23 Seven-Gate Correction & Qualification Sealing
- **Task ID:** `TASK-AUDIT-01`
- **Module:** `docs/STOCK_BOT_NOVEMBER_23_OBSERVATION_AUDIT.md`, `docs/STOCK_BOT_SESSION_QUALIFICATION_REPORT.md`
- **Priority:** **HIGH**
- **Current Status:** `VERIFIED`
- **Evidence Supporting Status:**
  - Gate G4 corrected from 100% to `NOT EVALUATED` (parity ratio: `N/A`).
  - Gate G7 corrected to `NOT EVALUATED (RUNTIME)` because 0 records do not prove runtime idempotency.
  - Regression test idempotency reported separately.
  - Session classification preserved as `AUDIT_BLOCKED`.
  - Zero qualification credit awarded to C6 (0/30) and C9 (0/50).
- **Acceptance Criteria:** Zero fabrication; full historical integrity maintained.

---

### TASK-VAL-01: Chronological Out-of-Sample Performance & Leakage Audit
- **Task ID:** `TASK-VAL-01`
- **Module:** `trading/monitoring/predictive_edge_verifier.py`, `trading/monitoring/first_passage_monitor.py`
- **Priority:** **HIGH**
- **Current Status:** `VERIFIED_OFFLINE (AWAITING PROSPECTIVE SESSIONS)`
- **Evidence Supporting Status:** Offline walk-forward validation and backtest suites pass with realistic friction (14 bps round-trip). Prospective sample remains at 0 qualifying sessions.
- **Actual Problem:** Commercial profitability cannot be asserted without statistically significant out-of-sample prospective evidence.
- **Root Cause:** Prospective sessions are required (30 sessions for C6, 50 trades for C9).
- **Dependencies:** Successful unblocked prospective sessions.
- **Acceptance Criteria:** Report explicitly states `INSUFFICIENT_EVIDENCE` for live profitability claims until prospective milestones are achieved.
- **Documentation Requirements:** Documented in `docs/PREDICTIVE_PERFORMANCE_VALIDATION_REPORT.md`.

---

## 3. Deduplicated & Obsolete Tasks Register

| Former ID / Phase Reference | Subject | Status | Disposition & Rationale |
|:---|:---|:---:|:---|
| `PHASE_4_18_RETRY` | Host restart recovery | `DUPLICATE` | Fully superseded by Phase 4.21 systemd user unit + `Linger=yes` + flock implementation. |
| `PHASE_4_20_SERVICE_CERT` | Service certification | `COMPLETE` | Tested and certified under PID 2139 (Nov 20) and PID 2302 (Nov 23). |
| `ROADMAP_ITEM_AUTONOMOUS_BROKER` | Automated live broker execution | `OBSOLETE` | Strict user decision: STOCK_BOT is decision-support only; live broker hard-locked (`STOCK_BOT_LIVE_BROKER_ENABLED=false`). |
| `BLOCK4_SETTLEMENT_RETRY` | Block 4 historical settlement | `COMPLETE` | Block 4 sealed, reconciled, and audited in Phase 5.2.37. |
| `C5_SYNTHETIC_BENCHMARK_EXPANSION`| Generate synthetic bars for C5 | `OBSOLETE / PROHIBITED` | Prohibited by non-negotiable governance rules (zero synthetic evidence). |
