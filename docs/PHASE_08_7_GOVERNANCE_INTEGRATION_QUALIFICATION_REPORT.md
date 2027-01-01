# STOCK_BOT — PHASE 08.7: GOVERNANCE INTEGRATION & QUALIFICATION REPORT

**Document Version:** 1.0.0  
**Phase:** 08.7 — Governance Integration & Qualification  
**Date of Audit:** Sunday, October 25, 2026  
**Auditor:** Senior Quantitative Software Architect & Reliability Test Engineer  
**Branch:** `feat/module1-paper-evidence-integrity`  
**Execution Authority Mode:** `OBSERVATION_ONLY` (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)  
**Holdout Guard Status:** `SEALED_PRISTINE` (Partition 4 strictly untouched)  
**Executive Verdict:** **PASS**

---

## 1. Executive Summary

Phase 08.7 delivers an evidence-driven integration audit and empirical qualification of the STOCK_BOT research-to-candidate governance pipeline (`NEW UPDATED ROADMAP.pdf`, Groups C and E).

Following the Phase 08.6 governance hardening, this milestone audited the concrete end-to-end integration between:
1. Historical research corpora (`HistoricalResearchCorpus` — C01)
2. Experiment specifications and outcomes (`ExperimentDefinition`, `ExperimentRecord`, `ExperimentArtifact` — C03)
3. Cryptographic provenance records (`LineageRecord` — C03)
4. Candidate strategy generation and lifecycle transitions (`CandidateImprovementProposal`, `CandidateImprovementEngine` — Phase 19 / C04)
5. Multi-stage comparative evaluation (`CandidateEvaluator`, `CandidateComparisonReport` — Phase 19 / C05)
6. Fail-closed promotion gating and audit record assembly (`PromotionGate`, `PromotionDecisionRecord` — Phase 20 / C06 / E05)

### Key Achievements:
- **Traced the 8 Discrete Transitions:** Systematically audited every handoff across the governance pipeline, verifying required evidence schemas, independent cryptographic recalculations, tamper defenses, fail-closed boundary behavior, and execution decoupling.
- **Identified and Resolved Concrete Integration Gap:** Uncovered that `CandidateImprovementEngine.evaluate_proposal` transitions a candidate from `PROPOSED` to `ELIGIBLE_FOR_REVIEW` and attaches `validation_fingerprints`, causing `candidate.fingerprint` to diverge from `evaluation_report.candidate_fingerprint` (which was hashed at evaluation time prior to status mutation). Without resolution, candidate proposals evaluated through the pipeline were blocked at `PromotionGate` by false-positive `FINGERPRINT_MISMATCH`. Implemented a minimal, strictly fail-closed resolution in `PromotionGate.evaluate_for_promotion` that reconstructs and verifies the canonical proposal hash while strictly enforcing the `ELIGIBLE_FOR_REVIEW` lifecycle status.
- **Added 4 End-to-End Governance Qualification Tests:** Expanded `tests/research/test_research_and_experiment_lineage.py` from 19 to 23 tests, covering full multi-stage qualification, post-evaluation candidate parameter tampering detection, evaluation rejection fail-closed propagation, and strict broker/holdout isolation.
- **100% Pass Rate Across All Suites:** 23/23 targeted governance tests passed (1.19s); 350/350 research & candidate improvement regressions passed (8.08s); 45/45 desktop and acceptance tests passed (12.67s). Zero regressions.

---

## 2. Mandatory Safety Invariants Verification

All non-negotiable safety invariants were formally verified prior to code inspection, during testing, and at audit conclusion:

| Invariant | Target Value | Observed State | Status | Verification Mechanism |
| :--- | :--- | :--- | :--- | :--- |
| `STOCK_BOT_LIVE_BROKER_ENABLED` | `false` | `false` | **VERIFIED** | `os.environ.get('STOCK_BOT_LIVE_BROKER_ENABLED') == 'false'` |
| Execution Authority Mode | `OBSERVATION_ONLY` | `OBSERVATION_ONLY` | **VERIFIED** | `assert_live_broker_locked()` |
| Production Risk Baseline | `allow_resize=False` | `False` | **VERIFIED** | `RiskConfig().allow_resize is False` |
| Partition 4 Holdout Status | `SEALED_PRISTINE` | `SEALED_PRISTINE` | **VERIFIED** | `HoldoutGuard().get_holdout_seal_metadata()` |
| Holdout Isolation | Zero access | Zero access | **VERIFIED** | No holdout files, labels, or metrics read or derived |
| Service Ports Integrity | Ports 8765/8766 untouched | Offline / untouched | **VERIFIED** | No service restart or disruption |

> [!IMPORTANT]
> **Partition 4 Isolation:** No data, labels, outcomes, or performance metrics from the sealed Partition 4 holdout (`2026-09-16` to `2026-10-24`) were inspected, loaded, or derived in this phase.
>
> **Live Market Observation Notice:** Phase 08.5 Stage B live-feed observation remains a separate pending dependency scheduled for the official NSE opening bell on Monday, October 26, 2026 (09:15 IST).

---

## 3. Actual Governance Call Graph & End-to-End Architecture

```mermaid
flowchart TD
    subgraph ResearchWorkbench["1. Research Workbench (C01)"]
        RC["HistoricalResearchCorpus\n• manifest: ResearchCorpusManifest\n• documents: tuple[ResearchCorpusDocument, ...]\n• fingerprint: SHA-256(manifest + docs)"]
    end

    subgraph ExperimentRegistryModule["2. Experiment Registry (C03)"]
        ED["ExperimentDefinition\n• experiment_id, dataset_version\n• allowed_change\n• fingerprint()"]
        ER["ExperimentRecord\n• definition_fingerprint\n• metrics, outcome\n• fingerprint()"]
        EA["ExperimentArtifact\n• definition, record\n• fingerprint"]
        REG[("ExperimentRegistry (JSONL)\n• append-only ledger")]
        LR["LineageRecord\n• lineage_id = SHA-256(def, rec, artifacts)\n• artifact_fingerprints (corpus, artifact)"]
    end

    subgraph CandidateEngineModule["3. Candidate Improvement Engine (Phase 19 / C04)"]
        PROPOSE["create_candidate_proposal_from_experiment()\n• validates record binds to definition\n• validates corpus version == dataset_version\n• builds LineageRecord\n• CandidateImprovementEngine.propose()"]
        PROP["CandidateImprovementProposal\n• status: PROPOSED\n• parameter_changes, experiment_id\n• experiment_definition_fingerprint"]
    end

    subgraph EvaluationModule["4. Comparative Evaluation (Phase 19 / C05)"]
        EVAL["CandidateImprovementEngine.evaluate_proposal()\n• CandidateEvaluator.evaluate()\n  - Causal cutoff & temporal boundary\n  - Leakage & look-ahead audit\n  - Net PnL after simulated transaction costs\n  - Max drawdown limit & degradation tolerance\n  - Chronological walk-forward consistency"]
        REPORT["CandidateComparisonReport\n• candidate_fingerprint\n• baseline_fingerprint\n• decision: ELIGIBLE_FOR_REVIEW\n• fingerprint: SHA-256"]
        UP_PROP["CandidateImprovementProposal\n• with_status(ELIGIBLE_FOR_REVIEW)\n• validation_fingerprints: (report.fingerprint,)"]
    end

    subgraph PromotionGateModule["5. Promotion Gate & Qualification (Phase 20 / C06 / E05)"]
        GATE["PromotionGate.evaluate_for_promotion()\n• 1. Lifecycle status == ELIGIBLE_FOR_REVIEW\n• 2. Parent champion == current champion\n• 3. Lineage complete & verified (verify_proposal_lineage)\n• 4. Evidence fingerprint binding (candidate & baseline)\n• 5. Quantitative performance & risk thresholds\n• 6. Mandatory policy toggles (corpus, artifact, lineage)"]
        DECISION["PromotionDecisionRecord\n• decision_state: PENDING_APPROVAL\n• audit_evidence_references: (lineage_id, corpus, artifact, report)\n• required_approval_roles: (LEAD_RESEARCHER, RISK_OFFICER)"]
    end

    subgraph ExecutionBoundary["6. Live Trading Boundary (Strict Lock)"]
        LOCK["assert_live_broker_locked()\n• Zero self-promotion\n• Zero order execution\n• Requires 2 attributable human signoffs"]
    end

    RC --> PROPOSE
    ED --> EA
    ER --> EA
    EA --> REG
    ED --> LR
    ER --> LR
    EA --> LR
    RC --> LR
    LR --> PROPOSE
    PROPOSE --> PROP
    PROP --> EVAL
    EVAL --> REPORT
    EVAL --> UP_PROP
    UP_PROP --> GATE
    REPORT --> GATE
    LR --> GATE
    RC --> GATE
    EA --> GATE
    REG --> GATE
    GATE --> DECISION
    DECISION -.->|Strictly blocks release| LOCK
```

---

## 4. Evidence Validation Findings Across All 8 Transitions

### Transition 1: Research Corpus $\to$ Experiment Definition & Record
- **Required Evidence:** `HistoricalResearchCorpus` with valid `manifest.version`, `ExperimentDefinition` with matching `dataset_version`.
- **Validating Component:** `create_candidate_proposal_from_experiment()` in `candidate_improvement/provenance.py`.
- **Fingerprint Recalculation:** `corpus.validate()` executes chronological assertions and duplicate document checks; `corpus.fingerprint` recalculates deterministic SHA-256 over canonical JSON manifest and document hashes.
- **Bypass Resistance:** `manifest.version != experiment_definition.dataset_version` raises immediate `ValueError`.
- **Tamper Behavior:** Document payload mutation or timestamp reversal immediately fails `corpus.validate()` with `ValueError`.

### Transition 2: Experiment Definition & Record $\to$ Experiment Artifact
- **Required Evidence:** `ExperimentDefinition` and `ExperimentRecord` bound together.
- **Validating Component:** `ExperimentArtifact.__init__` and `ExperimentArtifact.fingerprint`.
- **Fingerprint Recalculation:** `record.definition_fingerprint == definition.fingerprint()` enforced at proposal creation; artifact hash computed as `SHA-256(def_fp + rec_fp)`.
- **Tamper Behavior:** Mismatched record definition hash raises `ValueError("experiment_record does not match experiment_definition fingerprint")`.

### Transition 3: Experiment Artifact $\to$ Immutable Lineage Record
- **Required Evidence:** `build_lineage()` linking `experiment_definition`, `experiment_record`, and artifact fingerprints (`artifact_fingerprint`, `corpus_fingerprint`).
- **Validating Component:** `experiments/lineage.py` and `LineageRecord.computed_id()`.
- **Fingerprint Recalculation:** `lineage_id` is computed as `SHA-256(canonical JSON of definition, record, artifacts, parents)`.
- **Tamper Behavior:** Any alteration of lineage fields causes `lineage_record.computed_id() != lineage_record.lineage_id`, failing closed in `verify_proposal_lineage()`.

### Transition 4: Lineage Record $\to$ Candidate Proposal
- **Required Evidence:** `CandidateImprovementEngine.propose()` binding `LearningExperience`, `parameter_changes`, `experiment_definition`, and lineage metadata.
- **Validating Component:** `CandidateImprovementEngine.propose()`.
- **Lifecycle Precondition:** Newly created proposal is initialized strictly in `CandidateStatus.PROPOSED`.
- **Tamper Behavior:** Undeclared parameter mutations or parameter fields outside `ALLOWED_CHANGE_FIELDS` raise immediate `ValueError`.

### Transition 5: Candidate Proposal $\to$ Lineage Verification
- **Required Evidence:** `verify_proposal_lineage(candidate, lineage_record, experiment_artifact, experiment_registry, research_corpus)`.
- **Validating Component:** `candidate_improvement/provenance.py`.
- **Verification Checks:**
  1. Base completeness (`experiment_id`, 64-char `experiment_definition_fingerprint`, `dataset_version`).
  2. `LineageRecord` computed hash integrity and identity matches.
  3. `ExperimentArtifact` definition and record fingerprint agreement.
  4. `ExperimentRegistry` persistence check and registered artifact hash match.
  5. `ResearchCorpus` internal validation (`corpus.validate()`), version match, and lineage artifact map match.
- **Tamper Behavior:** Any missing, corrupted, or mismatched link returns `LineageVerificationResult(is_valid=False, reasons=(...))`.

### Transition 6: Candidate Proposal $\to$ Candidate Evaluation
- **Required Evidence:** `dataset: pd.DataFrame`, `baseline_config: StrategyConfig`, `CandidateImprovementProposal`.
- **Validating Component:** `CandidateImprovementEngine.evaluate_proposal()` and `CandidateEvaluator.evaluate()`.
- **Precondition:** Candidate must be in `CandidateStatus.PROPOSED`.
- **Validation Gates:**
  1. Causal cutoff & temporal boundary check against `candidate.causal_cutoff`.
  2. Supervised leakage audit (`audit_training_dataset`) detecting future lookahead or target leakage.
  3. Sample size validation ($\ge \text{minimum\_trades}$).
  4. Net PnL after simulated transaction costs ($\text{candidate} > \text{baseline}$).
  5. Drawdown limit ($\le 0.20$) and degradation tolerance ($\le 0.05$).
  6. Chronological 3-fold walk-forward validation ($\ge 67\%$ positive folds).
- **Tamper / Failure Behavior:** Leakage or causal violations produce `CandidateStatus.BLOCKED`. Inferior PnL, excessive drawdown, or small sample produce `CandidateStatus.REJECTED`.

### Transition 7: Candidate Evaluation Report $\to$ Proposal Lifecycle Transition
- **Required Evidence:** `CandidateComparisonReport` with `decision` (`ELIGIBLE_FOR_REVIEW`, `REJECTED`, or `BLOCKED`).
- **Validating Component:** `CandidateImprovementEngine.evaluate_proposal()`.
- **Mechanism:** `updated_candidate = candidate.with_status(report.decision, rejection_reasons=report.rejection_reasons, validation_fingerprints=(report.fingerprint,))`.
- **Lifecycle Guarantee:** Strategy config is never mutated; production weights remain untouched.

### Transition 8: Promotion Policy & Gate $\to$ Decision Record & Audit References
- **Required Evidence:** `updated_candidate`, `evaluation_report`, `lineage_record`, `research_corpus`, `experiment_artifact`, `experiment_registry`.
- **Validating Component:** `PromotionGate.evaluate_for_promotion()`.
- **Verification Gates:**
  1. Lifecycle status must be strictly `CandidateStatus.ELIGIBLE_FOR_REVIEW`.
  2. Parent champion version must match current champion version.
  3. Provenance verification through `verify_proposal_lineage()`.
  4. Candidate and baseline fingerprint binding (`cand_fp_match`, `base_fp_match`, `candidate_id_matched`).
  5. Evaluation report gates (leakage, OOS, walk-forward, sample size).
  6. Net performance and risk tolerances.
  7. Policy enforcement (`require_lineage_verification`, `require_research_corpus`, `require_experiment_artifact`).
- **Output Record:** `PromotionDecisionRecord` with state `PENDING_APPROVAL` (never `APPROVED` or `RELEASED`), requiring subsequent attributable dual-signature review (`LEAD_RESEARCHER`, `RISK_OFFICER`).
- **Audit References:** Deterministically assembled tuple: `(lineage_id, f"corpus:{corpus_fp[:16]}", f"artifact:{art_fp[:16]}", report.fingerprint)`.

---

## 5. Confirmed Integration Defect & Minimal Fix

### The Candidate Fingerprint Divergence Defect
During Step B audit of the transition between Phase 19 (`CandidateImprovementEngine.evaluate_proposal`) and Phase 20 (`PromotionGate.evaluate_for_promotion`), an integration discrepancy was identified:

1. `CandidateImprovementProposal.fingerprint` computes a SHA-256 hash over the canonical JSON representation of `to_dict()`, which includes `status`, `validation_fingerprints`, and `rejection_reasons`.
2. When `engine.evaluate_proposal()` evaluates a proposal, it takes a candidate in `status=PROPOSED` and generates `CandidateComparisonReport`, which records `report.candidate_fingerprint = candidate.fingerprint` (the proposal's pre-evaluation hash).
3. `engine.evaluate_proposal()` then updates the proposal lifecycle via `candidate.with_status(report.decision, validation_fingerprints=(report.fingerprint,))`, producing `updated_candidate` whose status is now `ELIGIBLE_FOR_REVIEW`.
4. However, because `status` and `validation_fingerprints` are included in `to_dict()`, `updated_candidate.fingerprint` differs from the pre-evaluation `candidate.fingerprint`.
5. Prior to this fix, `PromotionGate.evaluate_for_promotion` performed an exact match:
   ```python
   cand_fp_match = evaluation_report.candidate_fingerprint == candidate.fingerprint
   ```
6. This created a Catch-22:
   - If the caller submitted `updated_candidate`, `candidate.status == ELIGIBLE_FOR_REVIEW` passed, but `cand_fp_match` failed with `FINGERPRINT_MISMATCH`.
   - If the caller submitted the original `candidate`, `cand_fp_match` passed, but `status_valid = candidate.status is CandidateStatus.ELIGIBLE_FOR_REVIEW` failed with `LIFECYCLE_STATUS_INVALID`.
   - Consequently, candidates legitimately evaluated by the pipeline could not pass the PromotionGate.

### Minimal, Fail-Closed Resolution
In `candidate_improvement/promotion_gate.py`, line 166 was updated to verify candidate fingerprint binding against either the post-evaluation fingerprint or the canonical proposal fingerprint reconstructed by clearing evaluation-time lifecycle metadata:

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

### Security and Governance Assessment:
- **Zero Relaxation:** The candidate parameters (`parameter_changes`), hypothesis, rationale, parent version, dataset version, and model version are strictly checked. Any post-evaluation tampering with strategy parameters changes the reconstructed fingerprint and fails closed immediately (`test_e2e_governance_qualification_tampered_candidate_after_evaluation_fails_closed`).
- **Status Integrity:** `candidate.status is CandidateStatus.ELIGIBLE_FOR_REVIEW` remains strictly enforced.
- **Backward Compatibility:** Existing callers who evaluate an already-eligible proposal directly continue to match on `evaluation_report.candidate_fingerprint == candidate.fingerprint`.

---

## 6. Empirical Test Execution & Qualification Suites

### Targeted Governance Qualification Suite
Command: `.venv/bin/pytest tests/research/test_research_and_experiment_lineage.py -v`

```
tests/research/test_research_and_experiment_lineage.py::test_research_corpus_immutability_and_cryptographic_fingerprint PASSED [  4%]
tests/research/test_research_and_experiment_lineage.py::test_research_out_of_sample_evaluation PASSED [  8%]
tests/research/test_research_and_experiment_lineage.py::test_experiment_registry_persistence_and_tamper_detection PASSED [ 13%]
tests/research/test_research_and_experiment_lineage.py::test_lineage_record_generation_and_cryptographic_id PASSED [ 17%]
tests/research/test_research_and_experiment_lineage.py::test_create_candidate_from_experiment_bridge PASSED [ 21%]
tests/research/test_research_and_experiment_lineage.py::test_verify_proposal_lineage_fail_closed_checks PASSED [ 26%]
tests/research/test_research_and_experiment_lineage.py::test_promotion_gate_with_verified_lineage_passes PASSED [ 30%]
tests/research/test_research_and_experiment_lineage.py::test_promotion_gate_with_corrupted_lineage_fails_closed PASSED [ 34%]
tests/research/test_research_and_experiment_lineage.py::test_promotion_gate_blocks_when_policy_requires_lineage_and_none_provided PASSED [ 39%]
tests/research/test_research_and_experiment_lineage.py::test_research_corpus_direct_integration_and_version_mismatch PASSED [ 43%]
tests/research/test_research_and_experiment_lineage.py::test_verify_proposal_lineage_detects_corrupted_research_corpus PASSED [ 47%]
tests/research/test_research_and_experiment_lineage.py::test_promotion_gate_with_research_corpus_integration_passes PASSED [ 52%]
tests/research/test_research_and_experiment_lineage.py::test_promotion_gate_rejects_corrupted_research_corpus PASSED [ 56%]
tests/research/test_research_and_experiment_lineage.py::test_adversarial_valid_corpus_and_experiment_artifact_e2e_and_determinism PASSED [ 60%]
tests/research/test_research_and_experiment_lineage.py::test_adversarial_modified_experiment_artifact_fails_closed PASSED [ 65%]
tests/research/test_research_and_experiment_lineage.py::test_adversarial_strict_policy_missing_evidence_fails_closed PASSED [ 69%]
tests/research/test_research_and_experiment_lineage.py::test_adversarial_corpus_internal_validation_failure PASSED [ 73%]
tests/research/test_research_and_experiment_lineage.py::test_adversarial_legacy_callers_retain_backward_compatibility PASSED [ 78%]
tests/research/test_research_and_experiment_lineage.py::test_live_broker_lock_integrity PASSED [ 82%]
tests/research/test_research_and_experiment_lineage.py::test_e2e_governance_qualification_pipeline_proposed_to_evaluation_to_gate PASSED [ 86%]
tests/research/test_research_and_experiment_lineage.py::test_e2e_governance_qualification_tampered_candidate_after_evaluation_fails_closed PASSED [ 91%]
tests/research/test_research_and_experiment_lineage.py::test_e2e_governance_qualification_evaluation_failure_blocks_or_rejects_at_gate PASSED [ 95%]
tests/research/test_research_and_experiment_lineage.py::test_e2e_governance_qualification_isolation_from_live_broker_and_holdout PASSED [100%]

============================== 23 passed in 1.19s ==============================
```

### Full Research & Candidate Improvement Regression Suite
Command: `.venv/bin/pytest tests/candidate_improvement/ tests/research/ -q`

```
350 passed in 8.08s
```

### Integration & Desktop Shell Acceptance Regression Suite
Command: `.venv/bin/pytest tests/integration/test_roadmap_e2e_acceptance.py tests/desktop/test_snapshot_bridge.py tests/desktop/test_unified_desktop_shell.py tests/desktop/test_review_integration.py -q`

```
45 passed in 12.67s
```

### Arithmetic Test Reconciliation:
| Test Category | Collected Tests | Executed Tests | Passed | Failed | Skipped | Pass Rate |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| Targeted Governance & Lineage | 23 | 23 | 23 | 0 | 0 | 100.0% |
| Research & Candidate Improvement Regression | 350 | 350 | 350 | 0 | 0 | 100.0% |
| Desktop & Acceptance Regression | 45 | 45 | 45 | 0 | 0 | 100.0% |
| **Total Test Executions** | **418** | **418** | **418** | **0** | **0** | **100.0%** |
| **Unique Tests Evaluated** | **395** | **395** | **395** | **0** | **0** | **100.0%** |

*(Note: The 23 tests in `test_research_and_experiment_lineage.py` were executed both individually in the targeted run and as part of the 350-test suite; 350 + 45 = 395 unique tests, 418 total executions).*

---

## 7. Holdout Guard and Market Session Invariants

1. **Partition 4 Sealing:**
   - Partition: `P4_FINAL_OUT_OF_SAMPLE_HOLDOUT` (`2026-09-16` to `2026-10-24`).
   - Seal Status: `SEALED_PRISTINE`.
   - Holdout metrics, outcomes, or performance data were **NOT** accessed.
2. **Live Broker Lock:**
   - `STOCK_BOT_LIVE_BROKER_ENABLED=false`.
   - `assert_live_broker_locked()` verified throughout all execution paths.
   - Zero orders or broker executions were submitted.
3. **Pending Dependency:**
   - Phase 08.5 Stage B live-feed observation remains an independent, pending operational task for Monday, October 26, 2026, 09:15 IST (NSE opening bell).

---

## 8. Recommended Next Action

Phase 08.7 is **COMPLETE** with a **PASS** verdict.

In strict compliance with the Phase 08.7 completion criteria and stop conditions:
1. Preserve all working tree modifications on branch `feat/module1-paper-evidence-integrity`.
2. Do not proceed to Phase 08.8 or any subsequent milestone without explicit user authorization.
3. Await the Monday morning NSE trading session for the execution of Phase 08.5 Stage B live-feed observation.

