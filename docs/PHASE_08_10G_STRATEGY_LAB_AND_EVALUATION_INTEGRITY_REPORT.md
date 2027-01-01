# STOCK_BOT — Phase 08.10G Implementation & Qualification Report
## Strategy Lab Repair & Evaluation Integrity Hardening

**Date:** 2026-10-25T19:52:00+05:30  
**Branch:** `feat/module1-paper-evidence-integrity`  
**Verdict:** **PASS**

---

### 1. Executive Summary

Phase 08.10G successfully resolves the three security and governance defects identified during qualification:
1. **Workstream A — Strategy Lab Constructor Defect & DI Binding**:
   - Resolved the runtime crash at `desktop/server.py:165` where `ChampionController()` was instantiated without the required `store: CandidateImprovementStore` positional argument.
   - Wired explicit dependency injection into `DesktopHandler` and `create_desktop_server()`, accepting `candidate_store`, `candidate_store_path`, and `champion_controller`.
   - Added `DEFAULT_CANDIDATE_STORE_PATH = Path(".stock_bot_runtime/candidate_store.jsonl")` as the standard standalone runtime path.
   - Added `get_active_policy()` on `ChampionController` and `as_dict()` on `PromotionPolicy` to surface active policy configuration cleanly.
   - Verified that querying `/api/strategy_lab` returns HTTP 200 with complete active policy configuration, candidate summary counts, observation-only authority, and 0 live broker interactions.
2. **Workstream B — Evaluation Fingerprint Completeness (v2 Schema)**:
   - Upgraded `CandidateComparisonReport.fingerprint` to bind all decision-critical quantitative and qualitative metrics across both baseline and candidate profiles:
     - `expectancy`, `max_drawdown`, `net_pnl`, `profit_factor`, `regime_breakdown` (with deterministically sorted regime keys), `trade_count`, and `win_rate`.
     - `candidate_id`, `baseline_fingerprint`, `candidate_fingerprint`, `decision`, `rejection_reasons` (sorted), `limitations` (sorted), `cost_model_applied`, `stress_tests_passed`, `statistical_tests_passed`, `version: "v2"`.
   - Any mutation to ANY metric or boundary field alters `report.fingerprint`.
   - Added `legacy_v1_fingerprint` property to support audit inspection.
   - Fails closed on legacy v1 fingerprints (`EVALUATION_FINGERPRINT_MISMATCH`) on strict release gates without silently equating them.
3. **Workstream C — Store Concurrency & Cross-Process Coordination**:
   - Implemented OS-level advisory locking in `CandidateImprovementStore` using companion lockfile (`<path>.lock`) and `fcntl.flock(fileno, fcntl.LOCK_EX)`.
   - Added pre-write disk reload (`_load_from_disk()`) inside `_file_lock()` across all mutating methods (`save_evaluation()`, `save_proposal()`, `transition_status()`, `save_promotion_decision()`, `save_champion_record()`), ensuring process B detects prior writes from process A immediately before checking uniqueness.
   - Added explicit `handle.flush()` and `os.fsync(handle.fileno())` in `_append_to_disk()` before releasing the lock or updating memory, guaranteeing durable disk writes.
   - Updated `get_evaluation()` and `get_proposal()` to refresh from disk when an entity is missing from in-memory cache.

All 459 automated tests in the repository pass (459 passed, 0 failed, 100% pass rate).

---

### 2. Files Changed & Technical Rationale

| File | Changes Made | Technical Rationale |
|---|---|---|
| `desktop/server.py` | Added `DEFAULT_CANDIDATE_STORE_PATH`, updated `DesktopHandler` and `create_desktop_server()` to accept candidate store and controller dependencies, implemented `_get_champion_controller()` lazy resolver, and wired `/api/strategy_lab` response. | Fixes runtime `TypeError` in Strategy Lab, enables test isolation via dependency injection, and returns accurate operational state. |
| `candidate_improvement/champion_controller.py` | Added `get_active_policy()` accessor returning `self.policy`. | Provides safe, read-only introspection of the controller's active promotion policy without leaking mutable internals. |
| `candidate_improvement/models.py` | Added `as_dict()` method to `PromotionPolicy`. Upgraded `CandidateComparisonReport.fingerprint` to canonical v2 schema binding all 7 quantitative metrics for baseline and candidate, sorted lists/keys, and version metadata. Added `legacy_v1_fingerprint` property. | Prevents fingerprint-tampering vulnerability by guaranteeing any metric delta changes the cryptographic hash; surfaces policy parameters cleanly. |
| `candidate_improvement/store.py` | Implemented `_file_lock()` context manager using `fcntl.flock` on `<path>.lock`. Added `_load_from_disk()` pre-write reload and `os.fsync()` durable writes. Updated query methods to reload on cache miss. | Eliminates cross-process race conditions and ensures immutable append-only semantics across multiple OS processes. |
| `tests/research/test_governance_security_boundary.py` | Added 7 comprehensive regression tests (`test_sec_10g_01` to `test_sec_10g_07`). | Proves endpoint HTTP 200, fingerprint metric sensitivity, canonical invariant equivalence, legacy v1 fail-closed rejection, cross-process conflict rejection, idempotent deduplication, and cross-process read transparency. |

---

### 3. Workstream Details

#### Workstream A: Strategy Lab Repair
- **Root Cause**: The `/api/strategy_lab` route called `ChampionController()` without providing the mandatory `store: CandidateImprovementStore` argument, causing `TypeError: ChampionController.__init__() missing 1 required positional argument: 'store'`.
- **Resolution**:
  - `create_desktop_server()` now accepts `candidate_store: CandidateImprovementStore | None = None`, `candidate_store_path: Path | str | None = None`, and `champion_controller: ChampionController | None = None`.
  - Default resolution points to `DEFAULT_CANDIDATE_STORE_PATH = Path(".stock_bot_runtime/candidate_store.jsonl")`.
  - The handler builds or reuses the controller lazily, safely querying candidate proposals, active promotion policy, and champion history without broker interaction.

#### Workstream B: Evaluation Fingerprint Completeness (v2)
- **Previous Vulnerability**: The v1 fingerprint only bound `candidate_id`, `decision`, `rejection_reasons`, and validation boolean flags. Changes to net PnL, drawdown, win rate, or expectancy did not alter the digest, allowing candidate metrics to be tampered with undetected.
- **Canonical v2 Digest Formulation**:
  ```python
  metrics_payload = {
      "candidate_id": self.candidate_id,
      "baseline_fingerprint": self.baseline_fingerprint,
      "candidate_fingerprint": self.candidate_fingerprint,
      "decision": self.decision,
      "rejection_reasons": sorted(self.rejection_reasons),
      "limitations": sorted(self.limitations),
      "cost_model_applied": self.cost_model_applied,
      "stress_tests_passed": self.stress_tests_passed,
      "statistical_tests_passed": self.statistical_tests_passed,
      "baseline_metrics": {
          "net_pnl": self.baseline_metrics.net_pnl,
          "expectancy": self.baseline_metrics.expectancy,
          "max_drawdown": self.baseline_metrics.max_drawdown,
          "trade_count": self.baseline_metrics.trade_count,
          "win_rate": self.baseline_metrics.win_rate,
          "profit_factor": self.baseline_metrics.profit_factor,
          "regime_breakdown": {k: self.baseline_metrics.regime_breakdown[k] for k in sorted(self.baseline_metrics.regime_breakdown.keys())},
      },
      "candidate_metrics": {
          "net_pnl": self.candidate_metrics.net_pnl,
          "expectancy": self.candidate_metrics.expectancy,
          "max_drawdown": self.candidate_metrics.max_drawdown,
          "trade_count": self.candidate_metrics.trade_count,
          "win_rate": self.candidate_metrics.win_rate,
          "profit_factor": self.candidate_metrics.profit_factor,
          "regime_breakdown": {k: self.candidate_metrics.regime_breakdown[k] for k in sorted(self.candidate_metrics.regime_breakdown.keys())},
      },
      "version": "v2",
  }
  ```
- **Backward Compatibility & Fail-Closed Behavior**:
  - Legacy decisions recorded with v1 digests cannot pass strict release verification against v2-evaluated reports (`EVALUATION_FINGERPRINT_MISMATCH`). They must be re-evaluated under v2 canonical governance.

#### Workstream C: Store Concurrency & Coordination
- **Mechanism**:
  - An OS-level lockfile (`<store_path>.lock`) is locked exclusively with `fcntl.flock(fileno, fcntl.LOCK_EX)` during all write operations.
  - While holding the lock, `_load_from_disk()` synchronizes in-memory caches from disk before testing duplicate or conflict constraints.
  - Appends to the store file execute `handle.flush()` followed by `os.fsync(handle.fileno())` to guarantee on-disk persistence before releasing the lock.
  - Queries reload state on cache misses, allowing separate processes to see freshly committed records immediately.

---

### 4. Test Evidence & Regression Suite

#### Test Execution Summary
| Suite | Tests | Passed | Failed | Duration |
|---|---|---|---|---|
| `tests/research/test_governance_security_boundary.py` | 63 | 63 | 0 | 2.06s |
| `tests/research/test_research_and_experiment_lineage.py` | 23 | 23 | 0 | 1.11s |
| `tests/jarvis/test_security_and_resilience.py` | 8 | 8 | 0 | 0.60s |
| `tests/candidate_improvement/` | 219 | 219 | 0 | 10.06s |
| `tests/desktop/` + `tests/integration/` | 146 | 146 | 0 | 25.31s |
| **Total Automated Suite** | **459** | **459** | **0** | **39.14s** |

#### New Phase 08.10G Security Tests:
1. `test_sec_10g_01_strategy_lab_endpoint_successful_query`:
   - Validates that querying `/api/strategy_lab` returns HTTP 200, contains valid policy metadata (`max_evaluation_age_days: 30.0`, `require_persisted_evaluation: True`), reports candidate counts, and maintains `OBSERVATION_ONLY` with 0 broker calls.
2. `test_sec_10g_02_evaluation_fingerprint_sensitive_to_metric_modifications`:
   - Validates that modifying any quantitative metric (`net_pnl`, `max_drawdown`, `expectancy`, `win_rate`, `profit_factor`, `regime_breakdown`, `trade_count`) alters `CandidateComparisonReport.fingerprint`.
3. `test_sec_10g_03_canonical_fingerprint_invariance_and_hash_stability`:
   - Validates that two independently constructed reports with identical data yield the identical 64-character SHA-256 fingerprint regardless of regime key insertion order.
4. `test_sec_10g_04_legacy_fingerprint_fails_closed_in_release_gate`:
   - Validates that promoting with a legacy v1 fingerprint fails closed on controlled paper release with `EVALUATION_FINGERPRINT_MISMATCH`.
5. `test_sec_10g_05_store_cross_process_conflict_rejected`:
   - Validates that two independent store instances bound to the same file reject conflicting evaluation writes across simulated process boundaries (`DuplicateEvaluationError`).
6. `test_sec_10g_06_store_cross_process_idempotent_write_preserves_single_record`:
   - Validates that idempotent identical writes across processes succeed safely without creating duplicate records on disk or memory.
7. `test_sec_10g_07_store_cross_process_transparent_read`:
   - Validates that process B transparently reads evaluations saved by process A via cache-miss disk reload.

---

### 5. Mandatory Safety Invariants Verification

| Invariant | Target Requirement | Verified State | Proof / Verification Method |
|---|---|---|---|
| `STOCK_BOT_LIVE_BROKER_ENABLED` | Must remain `false` | `false` | Inspected runtime configuration & assertions in tests; 0 broker orders placed. |
| `ReviewAuthority` | Must remain `OBSERVATION_ONLY` | `OBSERVATION_ONLY` | Verified in desktop server tests and production controller invariants. |
| `RiskConfig` | Must remain `allow_resize=False` | `allow_resize=False` | Frozen baseline preserved across all models and gates. |
| `P4_FINAL_OUT_OF_SAMPLE_HOLDOUT` | Must remain `SEALED_PRISTINE` | `SEALED_PRISTINE` | 0 reads, 0 access requests, 0 imports of holdout partition data. |
| Live Execution / Orders | No broker interaction | Verified zero | All tests executed sandboxed without external broker network connections. |
| Branch Integrity | Preserve `feat/module1-paper-evidence-integrity` | Preserved | Verified clean git status on target branch. |
| Service Daemons | Ports 8765/8766 untouched | Untouched | Confirmed ports unallocated during test runs. |
| Phase 08.5 Stage B Live Feed | Awaiting live market session | Pending | Scheduled for Monday 09:15 IST opening bell; unimpacted by Phase 08.10G. |

---

### 6. Recommendations & Next Steps

1. **Phase 08.10G Governance Complete**:
   - The Strategy Lab endpoint is operational and safely bound.
   - Evaluation reports are canonically bound across all metrics under v2 hashing.
   - Storage concurrency is protected against cross-process corruption by OS file locks.
2. **Next Steps**:
   - Stop as instructed. Do not begin Phase 08.11 until authorized by the operator.

