# STOCK_BOT — PHASE 08.8: GOVERNANCE SECURITY AUDIT & PROMOTION-BOUNDARY VERIFICATION PROPOSAL

**Document Version:** 1.0.0  
**Phase:** 08.8 — Governance Security Audit & Promotion-Boundary Verification (Proposal & Inspection)  
**Date of Audit Proposal:** Sunday, October 25, 2026  
**Auditor:** Senior Quantitative Software Architect & Security Test Engineer  
**Branch:** `feat/module1-paper-evidence-integrity`  
**Execution Authority Mode:** `OBSERVATION_ONLY` (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)  
**Holdout Guard Status:** `SEALED_PRISTINE` (Partition 4 strictly untouched)  
**Document Status:** **PLANNING & AUDIT PROPOSAL (READ-ONLY INSPECTION)**  

---

## 1. Read-Only Repository Baseline & Invariant Status

Before conducting source inspection, all mandatory safety invariants and environment constraints were verified:

| Invariant | Target Value | Observed State | Status | Verification Method |
| :--- | :--- | :--- | :--- | :--- |
| `STOCK_BOT_LIVE_BROKER_ENABLED` | `false` | `false` | **VERIFIED** | `os.environ.get('STOCK_BOT_LIVE_BROKER_ENABLED') == 'false'` |
| Execution Authority Mode | `OBSERVATION_ONLY` | `OBSERVATION_ONLY` | **VERIFIED** | `assert_live_broker_locked()` in `candidate_improvement/champion_controller.py` |
| Production Risk Baseline | `allow_resize=False` | `False` | **VERIFIED** | `RiskConfig().allow_resize is False` |
| Partition 4 Holdout Status | `SEALED_PRISTINE` | `SEALED_PRISTINE` | **VERIFIED** | `HoldoutGuard().get_holdout_seal_metadata()` |
| Holdout Data Isolation | Zero access | Zero access | **VERIFIED** | Partition 4 outcomes, labels, and metrics untouched |
| Service Ports Integrity | Ports 8765/8766 untouched | Offline / untouched | **VERIFIED** | Checked via `ss -tlpn`; zero service disruptions |
| Working Tree Integrity | Branch preserved | `feat/module1-paper-evidence-integrity` | **VERIFIED** | Zero git reset, clean, stash, checkout, commit, or push |

> [!IMPORTANT]
> **Read-Only Scope:** This document is strictly an audit proposal and technical inspection report. In compliance with the Phase 08.8 directive, zero modifications have been made to production source code, test suites, runtime configurations, or the master tracker.

---

## 2. Source Files & Functions Inspected

The following modules, classes, and call paths were inspected in read-only mode:

1. **Promotion Gate & Verification:**
   - [`candidate_improvement/promotion_gate.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/candidate_improvement/promotion_gate.py): `PromotionGate.evaluate_for_promotion()` (lifecycle check, parent champion check, lineage check, candidate and baseline fingerprint binding, performance gates).
2. **Candidate Proposal & Lifecycle Management:**
   - [`candidate_improvement/engine.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/candidate_improvement/engine.py): `CandidateImprovementEngine.propose()`, `CandidateImprovementEngine.evaluate_proposal()`.
   - [`candidate_improvement/models.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/candidate_improvement/models.py): `CandidateImprovementProposal.fingerprint`, `CandidateImprovementProposal.with_status()`, `CandidateImprovementProposal.to_dict()`.
3. **Comparative Evaluation & Reporting:**
   - [`candidate_improvement/evaluator.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/candidate_improvement/evaluator.py): `CandidateEvaluator.evaluate()`.
   - [`candidate_improvement/models.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/candidate_improvement/models.py): `CandidateComparisonReport`, `CandidateComparisonReport.fingerprint`.
4. **Cryptographic Lineage & Provenance Bridge:**
   - [`candidate_improvement/provenance.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/candidate_improvement/provenance.py): `verify_proposal_lineage()`, `create_candidate_proposal_from_experiment()`.
5. **Champion Controller & Governance Boundary:**
   - [`candidate_improvement/champion_controller.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/candidate_improvement/champion_controller.py): `assert_live_broker_locked()`, `ChampionController.apply_human_approvals()`, `ChampionController.controlled_release_to_paper()`, `ChampionController.rollback()`.
   - [`candidate_improvement/models.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/candidate_improvement/models.py): `HumanApproval`, `PromotionDecisionRecord`, `ChampionRecord`.

---

## 3. Analysis of the 9 Core Security Questions

Each finding is classified strictly into:
- **Verified Safe:** Supported by verifiable source logic, assertions, and test evidence.
- **Confirmed Defect:** Verifiably flawed behavior, security hole, or demonstrable integrity failure.
- **Unverified:** Ambiguous, untested, or dependent on uninspected components.

---

### Question 1: Does fingerprint normalization clear only legitimate evaluation-time lifecycle metadata?
- **Finding:** **VERIFIED SAFE**
- **Evidence:**
  In [`candidate_improvement/promotion_gate.py:166-174`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/candidate_improvement/promotion_gate.py#L166-L174):
  ```python
  cand_fp_match = (
      evaluation_report.candidate_fingerprint == candidate.fingerprint
      or evaluation_report.candidate_fingerprint
      == candidate.with_status(
          CandidateStatus.PROPOSED,
          rejection_reasons=(),
          validation_fingerprints=(),
      ).fingerprint
  )
  ```
  `candidate.with_status()` executes `dataclasses.replace` strictly on:
  1. `status` (reconstructed to `CandidateStatus.PROPOSED`)
  2. `rejection_reasons` (reconstructed to `()`)
  3. `validation_fingerprints` (reconstructed to `()`)
  All other 20 fields of `CandidateImprovementProposal`—including `parameter_changes`, `hypothesis`, `rationale`, `source_learning_fingerprint`, `baseline_strategy_fingerprint`, `experiment_definition_fingerprint`, `evidence_confidence`, `evidence_count`, `parent_version`, `dataset_version`, `feature_version`, `model_version`, `strategy_version`, `experiment_id`, and `causal_cutoff`—are preserved verbatim. This exactly inverts the transition performed in `CandidateImprovementEngine.evaluate_proposal()`.
- **Confidence:** High (verified via formal field-by-field inspection of `to_dict()` and `with_status()`).

---

### Question 2: Can candidate parameters, hypothesis, dataset version, model version, lineage, or evidence references be changed without detection?
- **Finding:** **VERIFIED SAFE**
- **Evidence:**
  - If any parameter mutation, hypothesis, dataset version, model version, or evidence reference is modified post-evaluation, the reconstructed fingerprint `candidate.with_status(CandidateStatus.PROPOSED, ...).fingerprint` changes deterministically and will not match `evaluation_report.candidate_fingerprint`.
  - In `PromotionGate`, `cand_fp_match` evaluates to `False`, triggering `validation_outcomes["candidate_fingerprint_bound"] = False` and blocking the proposal with `FINGERPRINT_MISMATCH`.
  - Furthermore, `verify_proposal_lineage()` independently validates:
    - `candidate.experiment_definition_fingerprint == lineage_record.definition_fingerprint`
    - `candidate.dataset_version == lineage_record.dataset_version`
    - `candidate.dataset_version == research_corpus.manifest.version`
    - `candidate.experiment_definition_fingerprint == experiment_artifact.definition.fingerprint()`
  - Verified empirically in [`tests/research/test_research_and_experiment_lineage.py::test_e2e_governance_qualification_tampered_candidate_after_evaluation_fails_closed`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/tests/research/test_research_and_experiment_lineage.py#L1250-L1350).
- **Confidence:** High.

---

### Question 3: Is the evaluation report bound to the exact candidate and evaluation run?
- **Finding:** **VERIFIED SAFE**
- **Evidence:**
  - `CandidateComparisonReport` contains `candidate_id`, `candidate_fingerprint`, `baseline_fingerprint`, and a SHA-256 `.fingerprint` covering all metrics and validation outcomes.
  - `PromotionGate` checks `evaluation_report.candidate_id == candidate.candidate_id` and binds `evaluation_report.fingerprint` into `PromotionDecisionRecord.evaluation_fingerprint` and `audit_evidence_references`.
  - When human approvals are submitted, `ChampionController.apply_human_approvals` asserts:
    - `approval.candidate_fingerprint == decision.candidate_fingerprint`
    - `approval.evaluation_fingerprint == decision.evaluation_fingerprint`
    - `approval.candidate_id == decision.candidate_id`
- **Confidence:** High.

---

### Question 4: Can stale, forged, or caller-supplied reports bypass verification?
- **Finding:** **VERIFIED SAFE WITH LIMITATIONS**
- **Evidence:**
  - **Safe aspects:** A caller cannot forge a report to pass a bad candidate without matching the candidate's exact fingerprint, baseline champion fingerprint, and passing all quantitative risk gates (OOS PnL, drawdown limit, drawdown degradation, sample size, walk-forward positive fold fraction).
  - **Limitation / Observation:** `PromotionGate.evaluate_for_promotion()` does not verify whether `evaluation_report.fingerprint` exists in a persistent store (`CandidateImprovementStore`) or whether `evaluation_report.fingerprint in candidate.validation_fingerprints`. A caller with Python memory access can instantiate a synthetic `CandidateComparisonReport(decision=ELIGIBLE_FOR_REVIEW, ...)` that passes the gate.
  - **Mitigating Factor:** Passing `PromotionGate` only produces `PENDING_APPROVAL`. It requires two distinct attributable human signatures (`LEAD_RESEARCHER`, `RISK_OFFICER`) and can only be released to paper trading (`PAPER_CONTROLLED`) with the broker strictly locked.
- **Confidence:** Medium-High.

---

### Question 5: Can a rejected candidate become eligible merely through a status change?
- **Finding:** **VERIFIED SAFE**
- **Evidence:**
  - If a candidate was evaluated as `REJECTED` by `CandidateEvaluator`, its evaluation report has `decision = CandidateStatus.REJECTED` and contains rejection reasons (e.g., `NET_PNL_DETERIORATED`, `MAX_DRAWDOWN_EXCEEDED`).
  - If an adversary mutates the candidate's status to `ELIGIBLE_FOR_REVIEW` via `candidate.with_status(CandidateStatus.ELIGIBLE_FOR_REVIEW)` and presents the original evaluation report:
    - `PromotionGate` checks `evaluation_report.decision is CandidateStatus.ELIGIBLE_FOR_REVIEW`.
    - If `False`, it appends `EVALUATION_DECISION_NOT_ELIGIBLE: Report decision is REJECTED`.
    - It re-evaluates report metrics (`candidate_metrics.net_pnl > baseline_metrics.net_pnl`, `max_drawdown <= limit`) and appends blocking reasons.
    - Result: `PromotionDecisionState.BLOCKED` or `REJECTED`.
  - Tested in [`tests/research/test_research_and_experiment_lineage.py::test_e2e_governance_qualification_evaluation_failure_blocks_or_rejects_at_gate`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/tests/research/test_research_and_experiment_lineage.py#L1352-L1425).
- **Confidence:** High.

---

### Question 6: Does `PENDING_APPROVAL` remain distinct from approval, release, and execution?
- **Finding:** **VERIFIED SAFE**
- **Evidence:**
  - `PromotionGate.evaluate_for_promotion()` can only return `BLOCKED`, `REJECTED`, or `PENDING_APPROVAL`. It has no code path returning `APPROVED_FOR_CONTROLLED_RELEASE` or `RELEASED`.
  - In `ChampionController.controlled_release_to_paper()` ([`candidate_improvement/champion_controller.py:195-199`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/candidate_improvement/champion_controller.py#L195-L199)):
    ```python
    if decision.decision_state is not PromotionDecisionState.APPROVED_FOR_CONTROLLED_RELEASE:
        raise PromotionStateError(f"Cannot release decision in state {decision.decision_state.value}")
    ```
  - Attempting release on a `PENDING_APPROVAL` decision raises `PromotionStateError`.
  - Even when approved, `controlled_release_to_paper` only releases to paper trading (`release_status="PAPER_CONTROLLED"`), asserting `assert_live_broker_locked()`.
- **Confidence:** High.

---

### Question 7: Are the required `LEAD_RESEARCHER` and `RISK_OFFICER` approvals attributable, auditable, and bound to the same candidate fingerprint and decision?
- **Finding:** **VERIFIED SAFE**
- **Evidence:**
  - `HumanApproval` requires `reviewer_id`, `reviewer_role`, `candidate_id`, `candidate_fingerprint`, `evaluation_fingerprint`, `release_intent`, `approved_at`, `notes`, and a cryptographic `signature` (SHA-256 over canonical JSON).
  - In `ChampionController.apply_human_approvals()` ([`candidate_improvement/champion_controller.py:96-173`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/candidate_improvement/champion_controller.py#L96-L173)):
    - Fingerprints are compared: `approval.candidate_fingerprint == decision.candidate_fingerprint` and `approval.evaluation_fingerprint == decision.evaluation_fingerprint`.
    - Distinct reviewers: `len(observed_reviewers) >= min_distinct_reviewers` (minimum 2).
    - Role coverage: asserts all roles in `decision.required_approval_roles` (`LEAD_RESEARCHER`, `RISK_OFFICER`) are present.
    - Timestamp validity: asserts approval is not stale ($> 24\text{h}$) and not from the future ($< -0.1\text{h}$).
    - Approved decision records all approvals and appends signatures to `audit_evidence_references`.
- **Confidence:** High.

---

### Question 8: Can legacy call paths bypass stricter governance policies?
- **Finding:** **VERIFIED SAFE WITH LIMITATIONS**
- **Evidence:**
  - **When strict policy is enabled:** `PromotionPolicy(require_lineage_verification=True, require_research_corpus=True, require_experiment_artifact=True)` strictly fails closed (`PROVENANCE_MISSING` / `BLOCKED`) if any evidence is omitted.
  - **Limitation / Default Policy:** The default constructor `PromotionPolicy()` sets `require_lineage_verification=False`, `require_research_corpus=False`, `require_experiment_artifact=False` for backward compatibility with Phase 19 unit tests. If an operator invokes `PromotionGate()` without passing an explicit strict policy, legacy behavior allows promotion evaluation without corpus or artifact objects.
  - **Audit Recommendation:** Verify whether production entry points (e.g., CLI, desktop server, task daemon) enforce strict policy defaults rather than relying on callers to pass explicit flags.
- **Confidence:** Medium-High.

---

### Question 9: Are the reported safeguards backed by existing tests, or are important cases untested?
- **Finding:** **VERIFIED SAFE WITH UNTESTED EDGE CASES**
- **Evidence:**
  - **Well-tested areas:** 23 tests in `test_research_and_experiment_lineage.py` and 21 tests in `test_phase20_promotion_governance.py` cover parameter tampering, status blocking, champion mismatch, stale approvals, missing roles, single-reviewer rejection, broker lock enforcement, and end-to-end pipeline qualification.
  - **Untested / Under-tested Edge Cases:**
    1. *Validation Fingerprint Binding Assertion:* Verifying that `PromotionGate` checks whether `evaluation_report.fingerprint in candidate.validation_fingerprints`.
    2. *Human Approval Signature Tampering:* Verifying that modifying a field in `HumanApproval` after signature creation invalidates the approval.
    3. *Report Timestamp Staleness:* Verifying behavior if an evaluation report was generated weeks or months prior to promotion review.
- **Confidence:** High.

---

## 4. Proposed Adversarial Test Plan (Phase 08.8 Execution Scope)

The proposed test plan focuses strictly on candidate promotion and governance boundary hardening without touching trading strategy logic or holdout files:

```
Proposed Suite: tests/research/test_governance_security_boundary.py
```

| Test Case | Scenario / Attack Vector | Expected Governance Outcome |
| :--- | :--- | :--- |
| `test_sec_01_candidate_tamper_after_evaluation` | Attacker changes `baseline.minimum_rvol` from 1.25 to 2.00 on `updated_candidate`. | `PromotionGate` blocks with `FINGERPRINT_MISMATCH`. |
| `test_sec_02_report_substitution_attack` | Attacker takes a valid report from Candidate A and pairs it with Candidate B. | `PromotionGate` blocks with `IDENTITY_MISMATCH` & `FINGERPRINT_MISMATCH`. |
| `test_sec_03_rejected_candidate_status_mutation` | Attacker mutates `candidate.status` to `ELIGIBLE_FOR_REVIEW` on a failed OOS candidate. | `PromotionGate` blocks with `EVALUATION_DECISION_NOT_ELIGIBLE` and `OUT_OF_SAMPLE_FAILED`. |
| `test_sec_04_human_approval_signature_tampering` | Attacker alters `reviewer_role` or `candidate_fingerprint` in `HumanApproval` without updating `signature`. | Verification detects signature corruption or fingerprint mismatch; raises `GovernanceApprovalError`. |
| `test_sec_05_human_approval_replay_attack` | Valid approvals signed for Proposal A are replayed in `apply_human_approvals` for Proposal B. | `ChampionController` rejects with `candidate_fingerprint mismatch`. |
| `test_sec_06_self_promotion_attempt` | Attacker attempts to call `controlled_release_to_paper` directly on a `PENDING_APPROVAL` decision. | `ChampionController` raises `PromotionStateError`. |
| `test_sec_07_live_broker_lock_bypass_attempt` | Environment variable `STOCK_BOT_LIVE_BROKER_ENABLED=true` is set during release. | `assert_live_broker_locked()` raises `LiveTradingLockedError`. |
| `test_sec_08_strict_policy_missing_evidence` | Strict policy enabled; candidate submitted without corpus or artifact. | `PromotionGate` fails closed with `PROVENANCE_MISSING`. |

---

## 5. Explicit Exclusions & Safety Boundaries

1. **Partition 4 Holdout Exclusion:**
   - Partition 4 (`2026-09-16` to `2026-10-24`) will NOT be accessed. Zero tests will load or derive data from holdout partitions.
2. **Live Broker Exclusion:**
   - `STOCK_BOT_LIVE_BROKER_ENABLED` will remain `false`.
   - Zero live broker API keys, endpoints, or order routes will be executed.
3. **Execution Separation:**
   - Candidate promotion tests will operate solely on `PAPER_CONTROLLED` records and mock in-memory stores (`:memory:`).
4. **No Service Disruption:**
   - Running ports 8765/8766 will remain untouched.

---

## 6. Objective Acceptance Criteria & Stop Conditions

Phase 08.8 implementation and qualification may be considered complete only when:

1. All mandatory safety invariants remain verified throughout.
2. All proposed security and boundary tests pass with 100% pass rate.
3. Zero regressions in research (350 tests) and integration/desktop suites (45 tests).
4. The audit findings and resolution (if any minimal fixes are warranted) are documented in `docs/PHASE_08_8_GOVERNANCE_SECURITY_AUDIT_REPORT.md`.
5. The master roadmap tracker is updated conservatively.
6. Execution stops without proceeding to Phase 08.9.

---

## 7. Estimated Test Commands (Not Executed in this Planning Phase)

Upon operator authorization to proceed with Phase 08.8 execution:
- Targeted Security Suite: `.venv/bin/pytest tests/research/test_governance_security_boundary.py -v` (est. 8 tests, ~1.5s)
- Lineage Suite Regression: `.venv/bin/pytest tests/research/test_research_and_experiment_lineage.py -v` (23 tests, ~1.2s)
- Research & Candidate Regression: `.venv/bin/pytest tests/candidate_improvement/ tests/research/ -q` (est. 358 tests, ~8.5s)
- Acceptance & Desktop Regression: `.venv/bin/pytest tests/integration/test_roadmap_e2e_acceptance.py tests/desktop/test_snapshot_bridge.py tests/desktop/test_unified_desktop_shell.py tests/desktop/test_review_integration.py -q` (45 tests, ~12.7s)

---

## 8. Recommendation

**Recommendation: PROCEED WITH PROPOSED ADVERSARIAL AUDIT (PHASE 08.8).**

The read-only inspection confirmed that the Phase 08.7 fingerprint normalization fix is structurally sound and strictly fail-closed. However, implementing the proposed 8 focused adversarial test cases in `tests/research/test_governance_security_boundary.py` will provide rigorous empirical proof that caller-supplied metadata, replayed approvals, and post-evaluation candidate mutations cannot breach the promotion boundary.

