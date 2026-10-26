# STOCK_BOT — PHASE 08.6: RESEARCH-TO-CANDIDATE GOVERNANCE HARDENING REPORT

**Document Version:** 1.0.0  
**Phase:** 08.6 — Research-to-Candidate Governance Hardening  
**Date of Audit:** Sunday, October 25, 2026  
**Auditor:** Senior Software Architect, Reliability Engineer & Governance Auditor  
**Branch:** `feat/module1-paper-evidence-integrity`  
**Execution Authority Mode:** `OBSERVATION_ONLY` (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)  
**Holdout Guard Status:** `SEALED_PRISTINE` (Partition 4 untouched)  
**Executive Verdict:** **COMPLETE**

---

## 1. Executive Summary

Phase 08.6 validates and strengthens the C01 (Research Workbench) and C03 (Experiment Registry) integration within the STOCK_BOT Strategy Lab governance framework (`NEW UPDATED ROADMAP.pdf`, Group C).

Building directly upon the C01/C03 integration established in `docs/C01_C03_INTEGRATION_AUDIT_REPORT.md`, this phase audited the research-to-candidate-to-promotion boundary across 8 critical dimensions:
1. Independent recalculation and verification of research-corpus fingerprints.
2. Manifest version versus experiment dataset version consistency enforcement.
3. Document-level and payload-level tamper detection.
4. Experiment artifact identity and fingerprint verification against immutable lineage records.
5. Fail-closed policy handling for missing research corpus and experiment artifact evidence.
6. Verifier-driven promotion decisions rejecting caller-supplied status flags.
7. Strict determinism and traceability of audit evidence references across repeated evaluations.
8. Backward compatibility preservation for legacy callers omitting optional evidence.

Demonstrable coverage gaps were hardened with minimal, strictly fail-closed modifications. 19/19 targeted adversarial and lineage tests in `tests/research/test_research_and_experiment_lineage.py` passed with a 100% pass rate. Full regression suites across research (346 tests) and integration/acceptance (45 tests) passed with zero regressions.

---

## 2. Mandatory Preflight Safety Invariants

All four system safety invariants were verified empirically prior to and throughout test execution:

| Safety Invariant | Target Specification | Empirical Audit Result | Status |
| :--- | :--- | :--- | :--- |
| **Live Broker Orders** | `STOCK_BOT_LIVE_BROKER_ENABLED=false` | Environment default resolved to `false`. Zero broker execution pathways reachable. | **PASS (LOCKED)** |
| **Desktop Authority** | `ReviewAuthority.OBSERVATION_ONLY` | All 17 desktop views and review endpoints strictly observation-only. | **PASS (VERIFIED)** |
| **Risk Configuration** | `RiskConfig(allow_resize=False)` | Production baseline frozen; dynamic position resizing locked. | **PASS (FROZEN)** |
| **Partition 4 Holdout** | `HoldoutGuard.status == SEALED_PRISTINE` | `P4_FINAL_OUT_OF_SAMPLE_HOLDOUT` sealed. Zero access to holdout metrics or outcomes. | **PASS (SEALED)** |

- **Git Branch:** `feat/module1-paper-evidence-integrity`
- **Git Working Tree:** Preserved without modification, stash, reset, or branch switching.

---

## 3. Systematic Verification of the 8 Governance Dimensions

### 3.1 Dimension 1: Independent Research-Corpus Fingerprint Verification
- **Audit:** `HistoricalResearchCorpus.fingerprint` is a dynamic property computing SHA-256 over canonical JSON of `manifest` (schema_version, dataset_id, version, license) and all `ResearchDocument` contents (`content_hash`, `external_id`, `published_at`, `observed_at`, `available_at`, `symbols`, `entities`).
- **Hardening:** In `candidate_improvement/provenance.py::verify_proposal_lineage`, when `research_corpus` is supplied, `research_corpus.validate()` is invoked directly to enforce internal schema validity, document chronology (`available_at >= published_at`), and duplicate ID checks. The dynamically recomputed fingerprint is matched against `lineage_record.artifact_fingerprints["corpus_fingerprint"]`.

### 3.2 Dimension 2: Manifest & Dataset Version Consistency
- **Audit:** Consistency is enforced across all 3 lifecycle stages:
  1. *Candidate Creation:* `create_candidate_proposal_from_experiment` checks `research_corpus.manifest.version == experiment_definition.dataset_version`, raising `ValueError` on mismatch.
  2. *Lineage Verification:* `verify_proposal_lineage` checks both `research_corpus.manifest.version == candidate.dataset_version` and `lineage_record.dataset_version == candidate.dataset_version`.
  3. *Promotion Gating:* `PromotionGate.evaluate_for_promotion` forwards both corpus and lineage to `verify_proposal_lineage`, blocking with `PROVENANCE_MISMATCH` if versions diverge.

### 3.3 Dimension 3: Document-Level Tamper Detection
- **Audit:** Tested modifying a single document's payload while leaving manifest metadata untouched (`test_verify_proposal_lineage_detects_corrupted_research_corpus`).
- **Result:** Because `corpus.fingerprint` hashes all document payloads, any single-bit alteration alters the corpus fingerprint, triggering fail-closed rejection in `verify_proposal_lineage` and blocking the promotion gate.

### 3.4 Dimension 4: Experiment Artifact Validation
- **Audit:** Tested verifying `ExperimentArtifact` (binding `ExperimentDefinition` and `ExperimentRecord`).
- **Hardening:**
  - `create_candidate_proposal_from_experiment` now automatically binds `artifact_fingerprint = ExperimentArtifact(definition, record).fingerprint` into `LineageRecord.artifact_fingerprints`.
  - `verify_proposal_lineage` verifies that `experiment_artifact.fingerprint` matches `lineage_record.artifact_fingerprints["artifact_fingerprint"]` when both are supplied, in addition to checking experiment definition and record hashes.

### 3.5 Dimension 5: Fail-Closed Policy Enforcement for Missing Evidence
- **Hardening:** Extended `PromotionPolicy` with two explicit governance toggles:
  - `require_research_corpus: bool = False` (default False for legacy callers).
  - `require_experiment_artifact: bool = False` (default False for legacy callers).
- When `policy.require_research_corpus = True` and `research_corpus is None`, `PromotionGate` fails closed with:
  `PROVENANCE_MISSING: Promotion policy requires verified research corpus, but none was provided`.
- When `policy.require_experiment_artifact = True` and `experiment_artifact is None`, `PromotionGate` fails closed with:
  `PROVENANCE_MISSING: Promotion policy requires verified experiment artifact, but none was provided`.

### 3.6 Dimension 6: Promotion Gate Verifier Independence
- **Audit:** Verified that `PromotionGate.evaluate_for_promotion` ignores caller-supplied proposal status flags. Even if a caller presents `candidate.status = CandidateStatus.ELIGIBLE_FOR_REVIEW`, the gate runs `verify_proposal_lineage` independently on the raw objects and compares evaluation report fingerprints against proposal hashes (`cand_fp_match`, `base_fp_match`).

### 3.7 Dimension 7: Audit Reference Determinism and Traceability
- **Audit:** Tested evaluating identical candidates and evidence across successive runs (`test_adversarial_valid_corpus_and_experiment_artifact_e2e_and_determinism`).
- **Result:** Both runs produced identical `audit_evidence_references` containing the exact `LineageRecord.lineage_id`, `corpus:<hash[:16]>`, and `artifact:<hash[:16]>` in identical order.

### 3.8 Dimension 8: Backward Compatibility for Legacy Callers
- **Audit:** Tested invoking `create_candidate_proposal_from_experiment`, `verify_proposal_lineage`, and `PromotionGate.evaluate_for_promotion` without optional corpus and artifact arguments (`test_adversarial_legacy_callers_retain_backward_compatibility`).
- **Result:** All default policies passed cleanly without breaking legacy workflows.

---

## 4. Hardening Implementation Details

### 1. `candidate_improvement/models.py`
Extended `PromotionPolicy`:
```python
    require_lineage_verification: bool = False
    require_research_corpus: bool = False
    require_experiment_artifact: bool = False
```

### 2. `candidate_improvement/provenance.py`
- In `create_candidate_proposal_from_experiment`:
  - Automatically binds `"artifact_fingerprint": ExperimentArtifact(definition, record).fingerprint` into `merged_artifacts`.
  - Invokes `research_corpus.validate()` when corpus is supplied.
- In `verify_proposal_lineage`:
  - Audits `experiment_artifact.fingerprint` against `lineage_record.artifact_fingerprints["artifact_fingerprint"]`.
  - Invokes `research_corpus.validate()` to trap internal chronological corruption or duplicate documents.

### 3. `candidate_improvement/promotion_gate.py`
- In `evaluate_for_promotion`:
  - Enforces `require_research_corpus` and `require_experiment_artifact` policy flags.
  - Formats and appends `f"artifact:{experiment_artifact.fingerprint[:16]}"` to `decision.audit_evidence_references`.

### 4. `tests/research/test_research_and_experiment_lineage.py`
Added Section 4b with 5 comprehensive adversarial tests:
1. `test_adversarial_valid_corpus_and_experiment_artifact_e2e_and_determinism`
2. `test_adversarial_modified_experiment_artifact_fails_closed`
3. `test_adversarial_strict_policy_missing_evidence_fails_closed`
4. `test_adversarial_corpus_internal_validation_failure`
5. `test_adversarial_legacy_callers_retain_backward_compatibility`

---

## 5. Empirical Test Execution Results

All tests executed via `.venv/bin/python` using `pytest`:

### 5.1 Targeted Research Lineage Suite (19 Unique Tests)
Command: `.venv/bin/pytest tests/research/test_research_and_experiment_lineage.py -v`

| # | Test Name | Result | Duration | Scope |
| :---: | :--- | :---: | :---: | :--- |
| 1 | `test_research_corpus_immutability_and_cryptographic_fingerprint` | **PASSED** | 0.05s | Corpus determinism & immutability |
| 2 | `test_research_out_of_sample_evaluation` | **PASSED** | 0.04s | Temporal document boundaries |
| 3 | `test_experiment_registry_persistence_and_tamper_detection` | **PASSED** | 0.05s | JSONL registry tamper detection |
| 4 | `test_lineage_record_generation_and_cryptographic_id` | **PASSED** | 0.03s | LineageRecord hash binding |
| 5 | `test_create_candidate_from_experiment_bridge` | **PASSED** | 0.05s | Candidate proposal factory |
| 6 | `test_verify_proposal_lineage_fail_closed_checks` | **PASSED** | 0.04s | Tampered ID rejection |
| 7 | `test_promotion_gate_with_verified_lineage_passes` | **PASSED** | 0.06s | Lineage verification at gate |
| 8 | `test_promotion_gate_with_corrupted_lineage_fails_closed` | **PASSED** | 0.04s | Gate fail-closed on bad lineage |
| 9 | `test_promotion_gate_blocks_when_policy_requires_lineage_and_none_provided` | **PASSED** | 0.03s | Strict policy lineage requirement |
| 10 | `test_research_corpus_direct_integration_and_version_mismatch` | **PASSED** | 0.05s | Corpus binding & version check |
| 11 | `test_verify_proposal_lineage_detects_corrupted_research_corpus` | **PASSED** | 0.04s | Document payload tamper detection |
| 12 | `test_promotion_gate_with_research_corpus_integration_passes` | **PASSED** | 0.06s | Gate acceptance with corpus |
| 13 | `test_promotion_gate_rejects_corrupted_research_corpus` | **PASSED** | 0.04s | Gate rejection of bad corpus |
| 14 | `test_adversarial_valid_corpus_and_experiment_artifact_e2e_and_determinism` | **PASSED** | 0.07s | E2E with artifact + reference determinism |
| 15 | `test_adversarial_modified_experiment_artifact_fails_closed` | **PASSED** | 0.05s | Tampered artifact fail-closed |
| 16 | `test_adversarial_strict_policy_missing_evidence_fails_closed` | **PASSED** | 0.06s | Strict policy missing evidence checks |
| 17 | `test_adversarial_corpus_internal_validation_failure` | **PASSED** | 0.05s | Internal corpus schema/chronology check |
| 18 | `test_adversarial_legacy_callers_retain_backward_compatibility` | **PASSED** | 0.06s | Backward compatibility validation |
| 19 | `test_live_broker_lock_integrity` | **PASSED** | 0.01s | Live broker execution locked invariant |
| **Total** | **All 19 Lineage & Governance Tests** | **19 PASSED** | **1.12s** | **100% Pass Rate** |

### 5.2 Research & Candidate Improvement Regression Suite
Command: `.venv/bin/pytest tests/research/ tests/candidate_improvement/ -q`
- **Executed:** 346 tests
- **Result:** **346 passed** (0 failed, 0 skipped) in 8.12s

### 5.3 Desktop & Acceptance Regression Suite
Command: `.venv/bin/pytest tests/integration/test_roadmap_e2e_acceptance.py tests/desktop/test_snapshot_bridge.py tests/desktop/test_unified_desktop_shell.py tests/desktop/test_review_integration.py -q`
- **Executed:** 45 tests
- **Result:** **45 passed** (0 failed, 0 skipped) in 12.70s

---

## 6. Changed Files and Code Touchpoints

| File Path | Nature of Change | Scope |
| :--- | :--- | :--- |
| `candidate_improvement/models.py` | Implementation Extension | Added `require_research_corpus` and `require_experiment_artifact` policy toggles. |
| `candidate_improvement/provenance.py` | Implementation Hardening | Automatic `artifact_fingerprint` binding; `research_corpus.validate()` invocation; artifact fingerprint tamper auditing. |
| `candidate_improvement/promotion_gate.py` | Implementation Hardening | Enforced `require_research_corpus` and `require_experiment_artifact` policy flags; recorded `artifact:<fp>` into audit references. |
| `tests/research/test_research_and_experiment_lineage.py` | Test Expansion | Added 5 adversarial tests in Section 4b (19 total tests). |
| `docs/PHASE_08_6_GOVERNANCE_HARDENING_REPORT.md` | New Deliverable | Comprehensive qualification report. |
| `docs/MASTER_ROADMAP_TRACKER.md` | Tracker Update | Reconciled Phase 08.6 completion status. |

---

## 7. Handover Verdict & Next Dependency

- **Phase 08.6 Verdict:** **COMPLETE**. All 8 governance dimensions verified and hardened against adversarial tamper scenarios.
- **Unresolved Risks:** None. Live broker execution remains strictly locked, risk sizing frozen, and Partition 4 holdout pristine.
- **Next Dependency:**
  - `Phase 08.5 Stage B`: Live session observation scheduled for Monday, October 26, 2026, 09:15–15:30 IST opening bell.
  - Phase 08.7 will not begin without explicit operator authorization.

