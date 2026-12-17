# STOCK_BOT — PHASE 08.8: GOVERNANCE SECURITY & PROMOTION-BOUNDARY TEST REPORT

**Document Version:** 1.0.0  
**Phase:** 08.8 — Adversarial Governance Security Tests  
**Date of Audit & Testing:** Sunday, October 25, 2026  
**Auditor & Test Engineer:** Senior Quantitative Software Architect & Security Test Engineer  
**Branch:** `feat/module1-paper-evidence-integrity`  
**Execution Authority Mode:** `OBSERVATION_ONLY` (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)  
**Holdout Guard Status:** `SEALED_PRISTINE` (Partition 4 strictly untouched)  
**Executive Verdict:** **TESTS PASS — 2 POLICY HARDENING QUESTIONS IDENTIFIED**  

---

## 1. Executive Summary

Phase 08.8 establishes an empirical, adversarial security test suite evaluating the boundary between candidate strategy evaluation, promotion governance, attributable human authorization, and controlled release (`NEW UPDATED ROADMAP.pdf`, Groups C and E).

Following the Phase 08.8 planning proposal, 11 focused adversarial and investigative tests were implemented in [`tests/research/test_governance_security_boundary.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/tests/research/test_governance_security_boundary.py). In strict compliance with the execution authorization, zero production source code modifications were made.

### Core Audit Outcomes:
1. **Adversarial Test Suite (11/11 Passed):**
   - Verified fail-closed defense against post-evaluation candidate parameter mutations (`FINGERPRINT_MISMATCH`).
   - Verified rejection of cross-candidate evaluation report substitution (`IDENTITY_MISMATCH` and `FINGERPRINT_MISMATCH`).
   - Verified that mutating lifecycle status (`ELIGIBLE_FOR_REVIEW`) on an inferior or failing run cannot bypass evaluation decision gates.
   - Verified that approvals with mismatched candidate fingerprints or candidate IDs are rejected (`GovernanceApprovalError`).
   - Verified that approvals signed for Candidate A cannot be replayed on Candidate B.
   - Verified that unapproved `PENDING_APPROVAL` decisions raise `PromotionStateError` upon release attempts.
   - Verified that live broker lock enforcement cannot be bypassed (`LiveTradingLockedError`).
   - Verified that strict provenance policies fail closed when research corpus or experiment artifact evidence is omitted (`PROVENANCE_MISSING`).
2. **Investigation of the 3 Unverified Areas:**
   - **Evaluation Report Persistence:** `PromotionGate` operates as an in-memory boundary gate and evaluates `CandidateComparisonReport` objects without asserting persistence in `CandidateImprovementStore`.
   - **Approval Signature Verification:** `HumanApproval` auto-computes its signature upon instantiation if empty, but `ChampionController.apply_human_approvals()` currently validates field values (fingerprints, roles, staleness, distinct reviewers) without independently recalculating and verifying `approval.signature == sha256(canonical_payload)`.
   - **Evaluation Report Staleness:** `CandidateComparisonReport` records `created_at`, but `PromotionPolicy` contains no `max_evaluation_age_hours` parameter; reports of any age can be evaluated as long as the champion baseline fingerprint matches.
3. **Regression Integrity (440 Executions, 406 Unique Tests):**
   - 11/11 security boundary tests passed (1.13s).
   - 23/23 lineage qualification tests passed (1.13s).
   - 361/361 candidate improvement and research tests passed (8.20s).
   - 45/45 desktop and acceptance tests passed (12.72s).
   - Zero regressions.

---

## 2. Mandatory Safety Invariants Verification

All mandatory safety invariants were formally verified before test creation, during execution, and upon completion:

| Invariant | Target Value | Observed State | Status | Verification Mechanism |
| :--- | :--- | :--- | :--- | :--- |
| `STOCK_BOT_LIVE_BROKER_ENABLED` | `false` | `false` | **VERIFIED** | `os.environ.get('STOCK_BOT_LIVE_BROKER_ENABLED') == 'false'` |
| Execution Authority Mode | `OBSERVATION_ONLY` | `OBSERVATION_ONLY` | **VERIFIED** | `assert_live_broker_locked()` |
| Production Risk Baseline | `allow_resize=False` | `False` | **VERIFIED** | `RiskConfig().allow_resize is False` |
| Partition 4 Holdout Status | `SEALED_PRISTINE` | `SEALED_PRISTINE` | **VERIFIED** | `HoldoutGuard().get_holdout_seal_metadata()` |
| Holdout Data Isolation | Zero access | Zero access | **VERIFIED** | Partition 4 outcomes, labels, and metrics untouched |
| Service Ports Integrity | Ports 8765/8766 untouched | Offline / untouched | **VERIFIED** | Checked via `ss -tlpn`; zero service disruptions |
| Working Tree Integrity | Branch preserved | `feat/module1-paper-evidence-integrity` | **VERIFIED** | Zero git reset, clean, stash, checkout, commit, or push |

> [!IMPORTANT]
> **Partition 4 Isolation:** No data, labels, outcomes, or performance metrics from the sealed Partition 4 holdout (`2026-09-16` to `2026-10-24`) were inspected, loaded, or derived in this phase.
>
> **Live Market Observation Notice:** Phase 08.5 Stage B live-feed observation remains a separate pending dependency scheduled for the official NSE opening bell on Monday, October 26, 2026 (09:15 IST).

---

## 3. Adversarial Test Suite Details & Security Properties

Implemented in [`tests/research/test_governance_security_boundary.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/tests/research/test_governance_security_boundary.py):

### Section 1: The Eight Focused Security Tests

1. `test_sec_01_candidate_parameter_tampering_after_evaluation_is_rejected`:
   - **Attack Vector:** Attacker evaluates a candidate with `baseline.minimum_rvol = 1.25` (winning report generated), then modifies the proposal parameter to `2.50` before submitting to `PromotionGate`.
   - **Defense Property:** `candidate.with_status(PROPOSED, ...).fingerprint` reconstructs the proposal hash; parameter change causes hash mismatch with `evaluation_report.candidate_fingerprint`.
   - **Result:** `decision.decision_state == PromotionDecisionState.BLOCKED` with `FINGERPRINT_MISMATCH`.

2. `test_sec_02_evaluation_report_substitution_across_candidates_is_rejected`:
   - **Attack Vector:** Attacker generates a valid winning report for Candidate A (`CAND-SEC-001`) and attempts to promote Candidate B (`CAND-SEC-002`) using Candidate A's report.
   - **Defense Property:** `PromotionGate` checks `evaluation_report.candidate_id == candidate.candidate_id` and `evaluation_report.candidate_fingerprint == candidate.fingerprint`.
   - **Result:** `decision.decision_state == PromotionDecisionState.BLOCKED` with `IDENTITY_MISMATCH` and `FINGERPRINT_MISMATCH`.

3. `test_sec_03_rejected_candidate_cannot_be_promoted_by_mutating_lifecycle_status`:
   - **Attack Vector:** A candidate fails out-of-sample evaluation (`net_pnl` degraded, `decision = REJECTED`). Attacker sets `candidate.status = ELIGIBLE_FOR_REVIEW` and submits to `PromotionGate`.
   - **Defense Property:** `PromotionGate` audits report decision and recalculates quantitative net performance thresholds directly against baseline metrics.
   - **Result:** `decision.decision_state == PromotionDecisionState.BLOCKED` with `EVALUATION_DECISION_NOT_ELIGIBLE` and `OUT_OF_SAMPLE_FAILED`.

4. `test_sec_04_mutating_human_approval_payload_after_signing_is_rejected`:
   - **Attack Vector:** Attacker modifies `candidate_fingerprint` in a signed `HumanApproval` to match a different candidate.
   - **Defense Property:** `ChampionController.apply_human_approvals` asserts `approval.candidate_fingerprint == decision.candidate_fingerprint`.
   - **Result:** Raises `GovernanceApprovalError("candidate fingerprint mismatch")`.

5. `test_sec_05_human_approvals_cannot_be_replayed_across_candidates_or_decisions`:
   - **Attack Vector:** Legitimate approvals signed for Decision A (`CAND-A`) are submitted to authorize Decision B (`CAND-B`).
   - **Defense Property:** `ChampionController.apply_human_approvals` verifies candidate ID and candidate fingerprint binding on each approval.
   - **Result:** Raises `GovernanceApprovalError("candidate fingerprint mismatch")`.

6. `test_sec_06_pending_approval_decision_cannot_be_released_to_paper_without_approval`:
   - **Attack Vector:** Attacker calls `controlled_release_to_paper()` directly on a `PromotionDecisionRecord` in `PENDING_APPROVAL` state.
   - **Defense Property:** Lifecycle state gate strictly requires `decision_state == APPROVED_FOR_CONTROLLED_RELEASE`.
   - **Result:** Raises `PromotionStateError("Cannot release decision in state PENDING_APPROVAL")`.

7. `test_sec_07_live_broker_lock_enforcement_cannot_be_bypassed`:
   - **Attack Vector:** Environment configuration `STOCK_BOT_LIVE_BROKER_ENABLED=true` is present when release or strategy execution is attempted.
   - **Defense Property:** `assert_live_broker_locked()` fails closed without attempting order submission. Tested via isolated `pytest.monkeypatch`.
   - **Result:** Raises `LiveTradingLockedError("CRITICAL GOVERNANCE VIOLATION")`.

8. `test_sec_08_missing_research_corpus_or_artifact_rejected_when_strict_policy_requires`:
   - **Attack Vector:** Submitting a candidate for promotion review under strict policy (`require_research_corpus=True` or `require_experiment_artifact=True`) without providing the corresponding objects.
   - **Defense Property:** `PromotionGate` checks policy flags before lineage verifier invocation; missing evidence sets outcome to `False` and appends blocking reason.
   - **Result:** `decision.decision_state == PromotionDecisionState.BLOCKED` with `PROVENANCE_MISSING`.

---

### Section 2: Investigative Tests for the Three Unverified Areas

9. `test_investigate_01_evaluation_reports_persistence_not_checked_by_gate`:
   - **Investigation:** Does `PromotionGate` verify that an evaluation report exists in `CandidateImprovementStore` before review?
   - **Empirical Finding:** `PromotionGate` operates in-memory on the provided `CandidateComparisonReport` dataclass. When tested with an empty store (`:memory:`), `PromotionGate` still successfully evaluates the report and returns `PENDING_APPROVAL`.
   - **Classification:** **INTENTIONAL IN-MEMORY CONTRACT WITH PERSISTENCE SEPARATION**. `CandidateImprovementEngine.evaluate_proposal(..., store=store)` optionally handles persistence, while `PromotionGate` enforces cryptographic and quantitative boundary contracts.

10. `test_investigate_02_approval_signature_integrity_and_tamper_gap`:
    - **Investigation:** Does `ChampionController.apply_human_approvals()` independently verify `approval.signature == sha256(canonical_payload)`?
    - **Empirical Finding:** `HumanApproval.__post_init__` generates a signature if empty. However, if an approval is instantiated with an altered or forged `signature="forged_arbitrary_hex_digest"`, `ChampionController.apply_human_approvals()` verifies fields (`candidate_fingerprint`, `evaluation_fingerprint`, `candidate_id`, `age_hours`, roles, distinct reviewers), but does NOT recompute or verify the SHA-256 signature itself. The forged signature is accepted and appended to `audit_evidence_references`.
    - **Classification:** **CONFIRMED GOVERNANCE POLICY GAP / DEFECT**.

11. `test_investigate_03_report_staleness_not_gated_by_policy`:
    - **Investigation:** Can stale evaluation reports (e.g. 90 days old) be evaluated by `PromotionGate`?
    - **Empirical Finding:** Tested with a report whose `created_at` timestamp was 90 days in the past. `PromotionGate` evaluated the report and returned `PENDING_APPROVAL`. `PromotionPolicy` defines `max_approval_age_hours = 24.0` for human approvals, but has no `max_evaluation_age_hours` parameter for evaluation reports.
    - **Classification:** **POLICY HARDENING OPPORTUNITY**.

---

## 4. Empirical Test Results & Baseline Comparison

### Test Execution Commands & Outputs:

1. **Targeted Security Boundary Suite:**
   Command: `.venv/bin/pytest tests/research/test_governance_security_boundary.py -v`
   ```
   tests/research/test_governance_security_boundary.py::test_sec_01_candidate_parameter_tampering_after_evaluation_is_rejected PASSED [  9%]
   tests/research/test_governance_security_boundary.py::test_sec_02_evaluation_report_substitution_across_candidates_is_rejected PASSED [ 18%]
   tests/research/test_governance_security_boundary.py::test_sec_03_rejected_candidate_cannot_be_promoted_by_mutating_lifecycle_status PASSED [ 27%]
   tests/research/test_governance_security_boundary.py::test_sec_04_mutating_human_approval_payload_after_signing_is_rejected PASSED [ 36%]
   tests/research/test_governance_security_boundary.py::test_sec_05_human_approvals_cannot_be_replayed_across_candidates_or_decisions PASSED [ 45%]
   tests/research/test_governance_security_boundary.py::test_sec_06_pending_approval_decision_cannot_be_released_to_paper_without_approval PASSED [ 54%]
   tests/research/test_governance_security_boundary.py::test_sec_07_live_broker_lock_enforcement_cannot_be_bypassed PASSED [ 63%]
   tests/research/test_governance_security_boundary.py::test_sec_08_missing_research_corpus_or_artifact_rejected_when_strict_policy_requires PASSED [ 72%]
   tests/research/test_governance_security_boundary.py::test_investigate_01_evaluation_reports_persistence_not_checked_by_gate PASSED [ 81%]
   tests/research/test_governance_security_boundary.py::test_investigate_02_approval_signature_integrity_and_tamper_gap PASSED [ 90%]
   tests/research/test_governance_security_boundary.py::test_investigate_03_report_staleness_not_gated_by_policy PASSED [100%]

   ============================== 11 passed in 1.13s ==============================
   ```

2. **Lineage Qualification Suite:**
   Command: `.venv/bin/pytest tests/research/test_research_and_experiment_lineage.py -v`
   ```
   ============================== 23 passed in 1.13s ==============================
   ```

3. **Candidate Improvement & Research Regression Suite:**
   Command: `.venv/bin/pytest tests/candidate_improvement/ tests/research/ -q`
   ```
   361 passed in 8.20s
   ```

4. **Integration & Desktop Regression Suite:**
   Command: `.venv/bin/pytest tests/integration/test_roadmap_e2e_acceptance.py tests/desktop/test_snapshot_bridge.py tests/desktop/test_unified_desktop_shell.py tests/desktop/test_review_integration.py -q`
   ```
   45 passed in 12.72s
   ```

### Reconciliation Table:
| Suite | Baseline Count | Phase 08.8 Count | Delta | Status |
| :--- | :--- | :--- | :--- | :--- |
| `test_governance_security_boundary.py` | 0 | 11 | +11 | **ALL PASSED** |
| `test_research_and_experiment_lineage.py` | 23 | 23 | 0 | **ALL PASSED** |
| `tests/candidate_improvement/ tests/research/` | 350 | 361 | +11 | **ALL PASSED** |
| Desktop & Integration Suites | 45 | 45 | 0 | **ALL PASSED** |
| **Total Unique Tests Evaluated** | **395** | **406** | **+11** | **ALL PASSED** |
| **Total Test Invocations** | **418** | **440** | **+22** | **ALL PASSED** |

Zero test failures. Zero regressions.

---

## 5. Policy Hardening Questions for Operator Review

The adversarial audit highlighted two concrete areas where production governance can be strengthened in subsequent work:

### Question 1: Cryptographic Approval Signature Recalculation
- **Current Behavior:** `ChampionController.apply_human_approvals()` verifies that `approval.candidate_fingerprint == decision.candidate_fingerprint`, `approval.evaluation_fingerprint == decision.evaluation_fingerprint`, and checks reviewer roles and staleness. However, it does not recompute `expected_sig = sha256(canonical_payload)` and assert `approval.signature == expected_sig`.
- **Recommended Minimal Fix:** Add signature verification to `apply_human_approvals`:
  ```python
  expected_sig = approval.compute_signature()
  if approval.signature != expected_sig:
      raise GovernanceApprovalError(f"Approval '{approval.approval_id}' signature verification failed.")
  ```
- **Operator Decision Required:** Should cryptographic signature recalculation be enforced strictly in `ChampionController.apply_human_approvals()`?

### Question 2: Evaluation Report Staleness Threshold
- **Current Behavior:** Evaluation reports have no maximum age limit. A report generated 90 days ago can be reviewed for promotion today as long as the champion baseline fingerprint has not changed.
- **Recommended Minimal Fix:** Add `max_evaluation_age_days: float = 30.0` to `PromotionPolicy`, and assert in `PromotionGate` that `(now - report.created_at).total_seconds() / 86400 <= policy.max_evaluation_age_days`.
- **Operator Decision Required:** Should `PromotionPolicy` enforce an explicit validity horizon on evaluation reports (e.g. 14, 30, or 60 days)?

---

## 6. Stop Condition & Status

Phase 08.8 adversarial testing and reporting are complete.
In strict adherence to instructions:
- Zero production code was modified.
- No live trading or broker orders were executed.
- Partition 4 remains `SEALED_PRISTINE` and untouched.
- Phase 08.5 Stage B live market observation remains pending for Monday opening bell (October 26, 2026, 09:15 IST).
- Phase 08.9 has not been initiated.

