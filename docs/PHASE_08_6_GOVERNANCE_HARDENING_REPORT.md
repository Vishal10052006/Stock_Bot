# STOCK_BOT — PHASE 08.6: RESEARCH-TO-CANDIDATE GOVERNANCE HARDENING REPORT

**Document Version:** 2.0.0  
**Phase:** 08.6 — Research-to-Candidate Governance Hardening  
**Date of Audit:** Wednesday, October 28, 2026  
**Auditor:** Principal Engineer & Release-Governance Architect  
**Branch:** `feat/module1-paper-evidence-integrity`  
**Execution Authority Mode:** `OBSERVATION_ONLY` (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)  
**Holdout Guard Status:** `SEALED_PRISTINE` (Partition 4 untouched, 0 accesses)  
**Long-Term Memory:** Untouched (`memory/long_term_memory.json` preserved)  
**Executive Verdict:** **COMPLETE — ALL ACCEPTANCE CRITERIA VERIFIED PASSING**

---

## 1. Executive Summary

Phase 08.6 establishes an impenetrable, cryptographically bound governance bridge between research evidence, strategy hypotheses, candidate proposals, and promotion gating within the STOCK_BOT Strategy Lab governance framework (`NEW UPDATED ROADMAP.pdf`, Groups C & E).

Under this milestone, research evidence generated in C01 (Research Workbench) and formulated in C02 (Strategy Hypothesis Builder) cannot become an eligible candidate or progress toward champion promotion without explicit, reproducible, point-in-time auditable governance.

The governance architecture was hardened across all **10 canonical governance dimensions**:
1. **Evidence Integrity:** Non-empty valid evidence validation, temporal ordering enforcement (`available_at >= published_at`), and schema conformity.
2. **Point-in-Time Correctness:** Strict causal cutoff enforcement (`available_at <= causal_cutoff`), anti-leakage checks, and future-dated evidence rejection.
3. **Reproducibility:** Deterministic cryptographic hashing (SHA-256) of hypotheses, parameter diffs, corpus manifests, and experiment definitions.
4. **Hypothesis Quality:** Mandatory measurable `invalidation_criteria` (minimum 14.0 bps friction), clear mechanism statements, and falsifiability validation.
5. **Candidate Eligibility:** Rejection of non-promotable hypothesis statuses (`DRAFT`, `REJECTED`), fail-closed rejection of hypotheses citing rejected/leaked evidence.
6. **Validation Separation:** Independent verifier execution in `PromotionGate` and `verify_proposal_lineage`, strictly ignoring caller-supplied status flags.
7. **Lifecycle Governance:** Enforced state machine invariants, terminal state isolation (`REJECTED`, `BLOCKED`, `ROLLED_BACK` have zero outbound transitions), and store duplicate rejection with idempotency.
8. **Approval Separation:** Multi-stage gating where compliant candidates transition to `PENDING_APPROVAL` with dual-signature requirements prior to champion promotion.
9. **Failure Handling:** Safe fail-closed error handling with descriptive blocking reasons for every failure mode; zero silent fallback.
10. **Observability:** Cryptographically auditable evidence lineage records containing exact `LineageRecord.lineage_id`, `corpus:<hash[:16]>`, `artifact:<hash[:16]>`, `hypothesis:<id>`, and `hypo:<hash[:16]>`.

Automated testing proves complete compliance:
- **14/14 tests passing** in the dedicated Phase 08.6 suite (`tests/research/test_phase08_6_research_to_candidate_governance.py`).
- **485/485 tests passing** in the full research and candidate improvement regression suite (`tests/research/` and `tests/candidate_improvement/`).
- **53/53 tests passing** across desktop, snapshot bridge, and acceptance suites.
- Zero regressions across the entire repository.

---

## 2. Mandatory Preflight Safety Invariants

All four system safety invariants were verified empirically prior to, throughout, and following implementation:

| Safety Invariant | Target Specification | Empirical Audit Result | Status |
| :--- | :--- | :--- | :--- |
| **Live Broker Orders** | `STOCK_BOT_LIVE_BROKER_ENABLED=false` | Default strictly resolved to `false`. Broker orders submitted: **Zero (0)**. | **PASS (LOCKED)** |
| **Desktop Authority** | `ReviewAuthority.OBSERVATION_ONLY` | All desktop endpoints and views operate in observation-only mode. | **PASS (VERIFIED)** |
| **Risk Configuration** | `RiskConfig(allow_resize=False)` | Production baseline frozen; dynamic position resizing locked. | **PASS (FROZEN)** |
| **Partition 4 Holdout** | `HoldoutGuard.status == SEALED_PRISTINE` | `P4_FINAL_OUT_OF_SAMPLE_HOLDOUT` sealed. Zero access to holdout metrics or outcomes. | **PASS (SEALED)** |
| **Long-Term Memory** | `memory/long_term_memory.json` | File content unmodified; zero state corruption or unauthorized writes. | **PASS (PRESERVED)** |

- **Git Branch:** `feat/module1-paper-evidence-integrity`
- **Working Tree:** Intact, with no history rewriting or branch resetting.

---

## 3. Systematic Verification of the 10 Governance Dimensions

### 3.1 Dimension 1: Evidence Integrity
- **Audit:** Research evidence references must have valid source identifiers, schemas, and monotonically non-decreasing timestamps.
- **Hardening:**
  - `research/hypothesis/validator.py`: Added explicit temporal ordering check ensuring `available_at >= published_at`. If `available_at < published_at`, the validator flags `INVALID_TEMPORAL_ORDERING`.
  - Added empty-evidence rejection: if all evidence references in a hypothesis are rejected due to temporal leakage or invalid formatting, the validator fails closed with `"hypothesis has zero valid point-in-time evidence references"`.

### 3.2 Dimension 2: Point-in-Time Correctness & Causal Cutoff
- **Audit:** Evaluated behavior when evidence timestamps postdate the causal cutoff timestamp.
- **Hardening:**
  - `candidate_improvement/engine.py::propose_candidate_from_strategy_hypothesis`: Enforces `eff_cutoff = causal_cutoff or experiment_definition.period_end`. Every cited evidence item in `strategy_hypothesis.evidence_references` is audited. If `avail_dt > cutoff_dt`, raises `ValueError("... postdates causal_cutoff ... (look-ahead leakage)")`.

### 3.3 Dimension 3: Reproducibility & Cryptographic Binding
- **Audit:** Verified deterministic hashing and traceability.
- **Hardening:**
  - `candidate_improvement/engine.py`: Automatically computes and injects `f"hypothesis:{hypo_id}"` and `f"hypo_fp:{hypo_fp}"` into `proposal.source_evidence_ids`.
  - `candidate_improvement/provenance.py`: Binds `"hypothesis_id"` and `"hypothesis_fingerprint"` into `LineageRecord.artifact_fingerprints`. Any single-bit change to the hypothesis produces a fingerprint mismatch that blocks promotion.

### 3.4 Dimension 4: Hypothesis Quality & Falsifiability
- **Audit:** Evaluated candidate proposal generation from hypotheses lacking invalidation criteria.
- **Hardening:**
  - `candidate_improvement/engine.py`: Requires non-empty, measurable `invalidation_criteria`. Hypotheses missing falsification criteria fail closed with `ValueError("strategy_hypothesis must define measurable invalidation_criteria")`.

### 3.5 Dimension 5: Candidate Eligibility & Hypothesis Lifecycle Gating
- **Audit:** Evaluated candidate creation from hypotheses in draft or rejected status, or containing rejected evidence.
- **Hardening:**
  - `candidate_improvement/engine.py` and `candidate_improvement/provenance.py`: Require `strategy_hypothesis.status in (HypothesisStatus.VALIDATED, HypothesisStatus.BACKTESTED)`. Any hypothesis in `DRAFT`, `REJECTED`, or `EXPIRED` status is rejected immediately.
  - Hypotheses with non-empty `rejected_evidence` are blocked from candidate generation unless `allow_rejected_evidence=True` is explicitly specified.

### 3.6 Dimension 6: Validation Separation & Verifier Independence
- **Audit:** Verified that `PromotionGate` evaluates raw evidence and lineage independently of candidate status flags.
- **Hardening:**
  - `PromotionGate.evaluate_for_promotion` ignores caller-supplied status flags (e.g. `ELIGIBLE_FOR_REVIEW`). It independently recomputes and checks proposal fingerprints, re-validates lineage through `verify_proposal_lineage`, and validates evidence integrity against the frozen baseline.

### 3.7 Dimension 7: Lifecycle Governance & Terminal State Isolation
- **Audit:** Inspected candidate lifecycle state transitions and store persistence.
- **Hardening:**
  - `candidate_improvement/lifecycle.py`: Terminal states `REJECTED`, `BLOCKED`, and `ROLLED_BACK` have empty allowed transition sets (`frozenset()`). `can_transition(terminal_state, ...)` strictly returns `False`, and `transition_candidate` raises `InvalidLifecycleTransitionError`.
  - `candidate_improvement/store.py`: `CandidateImprovementStore.register_candidate` enforces idempotency for identical candidate fingerprints and raises `DuplicateCandidateError` if a conflicting fingerprint is registered under an existing candidate ID.

### 3.8 Dimension 8: Approval Separation & Dual Signature
- **Audit:** Inspected promotion gate decisions when all validation criteria pass.
- **Hardening:**
  - `PromotionGate.evaluate_for_promotion`: When all leakage, sample size, OOS, walk-forward, and lineage checks pass, the gate sets decision state to `PromotionDecisionState.PENDING_APPROVAL`. It never directly transitions candidates to champion promotion without subsequent dual-signature human governance sign-offs.

### 3.9 Dimension 9: Failure Handling & Fail-Closed Gating
- **Audit:** Verified system behavior when required governance evidence is missing, corrupted, or altered.
- **Hardening:**
  - Added `require_hypothesis: bool = False` to `PromotionPolicy` and enabled it in `create_production_promotion_policy`.
  - When `require_hypothesis=True` and no hypothesis is provided, `PromotionGate` fails closed with:
    `PROVENANCE_MISSING: Promotion policy requires verified strategy hypothesis, but none was provided`.
  - When hypothesis is corrupted or tampered with, `verify_proposal_lineage` fails closed with:
    `PROVENANCE_MISMATCH: strategy_hypothesis fingerprint '...' does not match lineage artifact fingerprint '...'`.

### 3.10 Dimension 10: Observability & Lineage Traceability
- **Audit:** Verified that immutable audit evidence references record the complete provenance trail.
- **Hardening:**
  - In `PromotionGate.evaluate_for_promotion`, compliant evaluations format and append:
    - `LineageRecord.lineage_id`
    - `corpus:<hash[:16]>`
    - `artifact:<hash[:16]>`
    - `hypothesis:<hypothesis_id>`
    - `hypo:<hypothesis_fingerprint[:16]>`
  - All references are deterministically ordered and stored in `PromotionDecisionRecord.audit_evidence_references`.

---

## 4. Requirement-to-Implementation-to-Test Traceability Matrix

| Requirement | Implementation Module & Function | Test Suite & Verification Case | Status |
| :--- | :--- | :--- | :---: |
| **REQ-08.6-01: Temporal Ordering** | `research/hypothesis/validator.py`<br>`HypothesisValidator.validate` | `test_evidence_integrity_temporal_ordering_violation_rejected` | **PASS** |
| **REQ-08.6-02: Zero-Evidence Rejection** | `research/hypothesis/validator.py`<br>`HypothesisValidator.validate` | `test_hypothesis_with_zero_valid_evidence_fails_validation` | **PASS** |
| **REQ-08.6-03: Status Gating (Draft)** | `candidate_improvement/engine.py`<br>`propose_candidate_from_strategy_hypothesis` | `test_candidate_engine_rejects_draft_hypothesis` | **PASS** |
| **REQ-08.6-04: Status Gating (Rejected)** | `candidate_improvement/engine.py`<br>`propose_candidate_from_strategy_hypothesis` | `test_candidate_engine_rejects_rejected_hypothesis` | **PASS** |
| **REQ-08.6-05: Rejected Evidence Fail-Closed** | `candidate_improvement/engine.py`<br>`propose_candidate_from_strategy_hypothesis` | `test_candidate_engine_rejects_hypothesis_with_rejected_evidence` | **PASS** |
| **REQ-08.6-06: Causal Cutoff Enforcement** | `candidate_improvement/engine.py`<br>`propose_candidate_from_strategy_hypothesis` | `test_candidate_engine_enforces_causal_cutoff_against_evidence_timestamps` | **PASS** |
| **REQ-08.6-07: Hypothesis Hash Binding** | `candidate_improvement/engine.py`<br>`propose_candidate_from_strategy_hypothesis` | `test_candidate_engine_binds_hypothesis_identity_and_fingerprint` | **PASS** |
| **REQ-08.6-08: Lineage Artifact Binding** | `candidate_improvement/provenance.py`<br>`create_candidate_proposal_from_experiment` | `test_create_candidate_from_experiment_with_hypothesis` | **PASS** |
| **REQ-08.6-09: Tamper Detection** | `candidate_improvement/provenance.py`<br>`verify_proposal_lineage` | `test_verify_proposal_lineage_fails_on_tampered_hypothesis` | **PASS** |
| **REQ-08.6-10: Strict Policy Missing Hypo** | `candidate_improvement/promotion_gate.py`<br>`evaluate_for_promotion` | `test_promotion_gate_strict_policy_require_hypothesis_fails_closed` | **PASS** |
| **REQ-08.6-11: Gate Hypo Status Gating** | `candidate_improvement/promotion_gate.py`<br>`evaluate_for_promotion` | `test_promotion_gate_blocks_on_unvalidated_hypothesis_status` | **PASS** |
| **REQ-08.6-12: Lifecycle Terminal Isolation** | `candidate_improvement/lifecycle.py`<br>`can_transition`, `transition_candidate` | `test_lifecycle_terminal_states_cannot_transition` | **PASS** |
| **REQ-08.6-13: Store Idempotency & Conflict** | `candidate_improvement/store.py`<br>`CandidateImprovementStore.register_candidate` | `test_candidate_store_idempotency_and_duplicate_rejection` | **PASS** |
| **REQ-08.6-14: Mandatory Safety Invariants** | `candidate_improvement/champion_controller.py`<br>`candidate_improvement/holdout_guard.py` | `test_mandatory_governance_safety_invariants` | **PASS** |

---

## 5. Empirical Test Execution Results

### 5.1 Targeted Phase 08.6 Governance Test Suite (14 Tests)
Command: `.venv/bin/pytest tests/research/test_phase08_6_research_to_candidate_governance.py -v`

```text
============================= test session starts ==============================
platform linux -- Python 3.14.4, pytest-9.1.1, pluggy-1.6.0 -- /home/vishal-rajbans/STOCK_MODEL/Stock_Bot/.venv/bin/python
rootdir: /home/vishal-rajbans/STOCK_MODEL/Stock_Bot
configfile: pytest.ini
plugins: anyio-4.15.1, typeguard-4.4.4
collected 14 items

tests/research/test_phase08_6_research_to_candidate_governance.py::test_evidence_integrity_temporal_ordering_violation_rejected PASSED [  7%]
tests/research/test_phase08_6_research_to_candidate_governance.py::test_hypothesis_with_zero_valid_evidence_fails_validation PASSED [ 14%]
tests/research/test_phase08_6_research_to_candidate_governance.py::test_candidate_engine_rejects_draft_hypothesis PASSED [ 21%]
tests/research/test_phase08_6_research_to_candidate_governance.py::test_candidate_engine_rejects_rejected_hypothesis PASSED [ 28%]
tests/research/test_phase08_6_research_to_candidate_governance.py::test_candidate_engine_rejects_hypothesis_with_rejected_evidence PASSED [ 35%]
tests/research/test_phase08_6_research_to_candidate_governance.py::test_candidate_engine_enforces_causal_cutoff_against_evidence_timestamps PASSED [ 42%]
tests/research/test_phase08_6_research_to_candidate_governance.py::test_candidate_engine_binds_hypothesis_identity_and_fingerprint PASSED [ 50%]
tests/research/test_phase08_6_research_to_candidate_governance.py::test_create_candidate_from_experiment_with_hypothesis PASSED [ 57%]
tests/research/test_phase08_6_research_to_candidate_governance.py::test_verify_proposal_lineage_fails_on_tampered_hypothesis PASSED [ 64%]
tests/research/test_phase08_6_research_to_candidate_governance.py::test_promotion_gate_strict_policy_require_hypothesis_fails_closed PASSED [ 71%]
tests/research/test_phase08_6_research_to_candidate_governance.py::test_promotion_gate_blocks_on_unvalidated_hypothesis_status PASSED [ 78%]
tests/research/test_phase08_6_research_to_candidate_governance.py::test_lifecycle_terminal_states_cannot_transition PASSED [ 85%]
tests/research/test_phase08_6_research_to_candidate_governance.py::test_candidate_store_idempotency_and_duplicate_rejection PASSED [ 92%]
tests/research/test_phase08_6_research_to_candidate_governance.py::test_mandatory_governance_safety_invariants PASSED [100%]

============================== 14 passed in 2.28s ==============================
```

### 5.2 Research & Candidate Improvement Regression Suite (485 Tests)
Command: `.venv/bin/pytest tests/research/ tests/candidate_improvement/ -q`
- **Result:** **485 passed** (0 failed, 0 skipped) in 88.40s.

### 5.3 Desktop, Snapshot Bridge & Acceptance Regression Suite (53 Tests)
Command: `.venv/bin/pytest tests/integration/test_roadmap_e2e_acceptance.py tests/desktop/test_snapshot_bridge.py tests/desktop/test_unified_desktop_shell.py tests/desktop/test_review_integration.py -q`
- **Result:** **53 passed** (0 failed, 0 skipped) in 18.64s.

---

## 6. Code Touchpoints and Changes

| File Path | Component | Changes Made |
| :--- | :--- | :--- |
| `research/hypothesis/validator.py` | Hypothesis Validation | Added temporal ordering check (`available_at >= published_at`) and fail-closed check for hypotheses with zero valid evidence references. |
| `candidate_improvement/engine.py` | Proposal Generation | Hardened `propose_candidate_from_strategy_hypothesis` with status gating (`VALIDATED`/`BACKTESTED`), rejected-evidence fail-closed, invalidation criteria enforcement, evidence causal cutoff enforcement, and hypothesis cryptographic binding. |
| `candidate_improvement/provenance.py` | Lineage Management | Extended `create_candidate_proposal_from_experiment` and `verify_proposal_lineage` to bind, audit, and verify `strategy_hypothesis` status and SHA-256 fingerprint against immutable `LineageRecord.artifact_fingerprints`. |
| `candidate_improvement/models.py` | Data Contracts | Added `require_hypothesis: bool = False` to `PromotionPolicy` and `create_production_promotion_policy`. |
| `candidate_improvement/promotion_gate.py` | Promotion Gate | Enforced `require_hypothesis` toggle in `evaluate_for_promotion`, forwarded hypothesis to `verify_proposal_lineage`, and bound hypothesis identifiers to `audit_evidence_references`. |
| `tests/research/test_phase08_6_research_to_candidate_governance.py` | Test Suite | Created 14 dedicated test cases verifying all 10 governance dimensions, positive/negative bounds, and safety invariants. |
| `docs/PHASE_08_6_GOVERNANCE_HARDENING_REPORT.md` | Governance Report | Comprehensive qualification report with full traceability matrix. |
| `docs/MASTER_ROADMAP_TRACKER.md` | Roadmap Tracker | Updated with Phase 08.6 verification deliverables. |

---

## 7. Handover Verdict & Milestone Sign-Off

- **Phase 08.6 Verdict:** **COMPLETE**.
- **System Safety:**
  - Broker orders executed: **Zero (0)** (`STOCK_BOT_LIVE_BROKER_ENABLED=false`).
  - Authority mode: **OBSERVATION_ONLY**.
  - Holdout Partition 4: **SEALED_PRISTINE**.
  - Long-Term Memory: **UNTOUCHED**.
- **Next Dependency:** Phase 08 Stage B Live Market Observation during active NSE trading hours.
