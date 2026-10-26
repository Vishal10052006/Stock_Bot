# STOCK_BOT — C01/C03 RESEARCH WORKBENCH & EXPERIMENT REGISTRY INTEGRATION AUDIT REPORT

**Document Version:** 1.0.0  
**Audit Date:** Sunday, October 25, 2026  
**Auditor:** Senior Software Architect, Research Infrastructure & Promotion Governance Auditor  
**Branch:** `feat/module1-paper-evidence-integrity`  
**Milestones Audited:** C01 (Research Workbench) & C03 (Experiment Registry)  
**Execution Authority Mode:** `OBSERVATION_ONLY` (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)  
**Holdout Guard Status:** `SEALED_PRISTINE` (Partition 4 untouched)  
**Status Verdict:** **COMPLETE**

---

## 1. Executive Summary

This report documents the architectural audit, interface specification, gap analysis, and implementation closure for **C01 (Research Workbench)** and **C03 (Experiment Registry)** within the STOCK_BOT Strategy Lab roadmap (`NEW UPDATED ROADMAP.pdf`, Group C).

Prior to this workstream, both C01 (`research/corpus/schema.py`, `research/contracts.py`) and C03 (`experiments/definition.py`, `experiments/record.py`, `experiments/lineage.py`, `self_learning/experiments.py`) existed as independent, high-integrity modules. However, the cryptographic bridge connecting Research Workbench corpora (`HistoricalResearchCorpus`) directly through experiment definition, candidate proposals, lineage verification, and the Phase 20 `PromotionGate` relied on caller-supplied dictionaries without direct schema verification, version consistency checks, or corpus fingerprint validation at the gate.

This workstream implemented the smallest compatible, strictly fail-closed extension to establish end-to-end cryptographic lineage across all 6 stages of the Strategy Lab pipeline. 14 targeted integration tests in `tests/research/test_research_and_experiment_lineage.py` passed with a 100% pass rate, and full regression suites (341 tests across research and candidate improvement) passed with zero regressions.

---

## 2. Mandatory Preflight Verification & Invariants

All four system safety invariants were verified empirically:

| Invariant | Specification | Empirical Finding | Status |
| :--- | :--- | :--- | :--- |
| **Live Broker Orders** | `STOCK_BOT_LIVE_BROKER_ENABLED=false` | Environment default `false`; 0 broker execution routines reachable. | **PASS (LOCKED)** |
| **Desktop Authority** | `ReviewAuthority.OBSERVATION_ONLY` | All 17 read models and review endpoints strictly observation-only. | **PASS (VERIFIED)** |
| **Risk Configuration** | `RiskConfig(allow_resize=False)` | Production baseline frozen; dynamic position resizing locked. | **PASS (FROZEN)** |
| **Partition 4 Holdout** | `HoldoutGuard.status == SEALED_PRISTINE` | `P4_FINAL_OUT_OF_SAMPLE_HOLDOUT` sealed. Zero access to holdout metrics. | **PASS (SEALED)** |

- **Git Branch:** `feat/module1-paper-evidence-integrity`
- **Git Working Tree:** Preserved without modification, stash, reset, or branch switching.

---

## 3. End-to-End Integration Contract Architecture

The unified Strategy Lab integration pipeline is deterministically structured across 6 causal stages:

```
[ Stage 1: C01 Research Workbench ]
  HistoricalResearchCorpus
    ├── ResearchCorpusManifest (dataset_id, version, source, timestamps)
    ├── ResearchCorpusDocument tuple (ResearchDocument, content_hash)
    └── fingerprint (Deterministic SHA-256 over manifest + content)
           │
           ▼
[ Stage 2: C03 Experiment Specification & Execution ]
  ExperimentDefinition (experiment_id, hypothesis, dataset_version, parameters)
    ├── fingerprint() -> 64-char SHA-256
  ExperimentRecord (definition_fingerprint, metrics, status, notes)
    └── fingerprint() -> 64-char SHA-256
           │
           ▼
[ Stage 3: Cryptographic Lineage & Registry Binding ]
  build_lineage() -> LineageRecord
    ├── experiment_id & definition_fingerprint
    ├── record_fingerprint & dataset_version
    ├── artifact_fingerprints (corpus_fingerprint, corpus_manifest_fingerprint)
    └── computed_id() -> 64-char SHA-256
  ExperimentRegistry.register(definition, record) [JSONL / SQLite persistence]
           │
           ▼
[ Stage 4: Phase 19 Candidate Improvement Proposal ]
  create_candidate_proposal_from_experiment()
    ├── CandidateImprovementProposal
    │     ├── candidate_id & status (PROPOSED)
    │     ├── experiment_id & experiment_definition_fingerprint
    │     ├── dataset_version & causal_cutoff
    │     └── parameter_changes
    └── LineageRecord (binding research corpus & experiment artifacts)
           │
           ▼
[ Stage 5: Lineage & Provenance Verification ]
  verify_proposal_lineage() -> LineageVerificationResult
    ├── Tamper Check: lineage_record.computed_id() == lineage_record.lineage_id
    ├── Identity Check: experiment_id & definition_fingerprint match proposal
    ├── Version Check: research_corpus.manifest.version == candidate.dataset_version
    ├── Artifact Check: lineage_record contains corpus_fingerprint == corpus.fingerprint
    └── Registry Audit: experiment registered with matching record fingerprint
           │
           ▼
[ Stage 6: Phase 20 Promotion Governance Gate ]
  PromotionGate.evaluate_for_promotion()
    ├── Checks lifecycle status (ELIGIBLE_FOR_REVIEW)
    ├── Checks champion parent match & complete provenance fields
    ├── Consumes verified LineageRecord & HistoricalResearchCorpus
    ├── Verifies candidate/baseline fingerprint binding with evaluation report
    ├── Evaluates leakage, OOS, walk-forward, net PnL, and max drawdown limits
    └── Emits PromotionDecisionRecord (PENDING_APPROVAL or BLOCKED/REJECTED)
```

---

## 4. Gap Analysis & Resolved Implementation Deficiencies

Prior to this workstream, an audit identified the following specific integration gaps:

1. **Disconnected Research Corpus Schema:**
   - Callers invoking `create_candidate_proposal_from_experiment` had to manually extract and pass arbitrary strings in `artifact_fingerprints={"corpus_fingerprint": ...}`.
   - No programmatic validation existed to guarantee that `research_corpus.manifest.version` matched `experiment_definition.dataset_version`.
2. **Missing Research Corpus Verification in Lineage Auditor:**
   - `verify_proposal_lineage` accepted `lineage_record`, `experiment_artifact`, and `experiment_registry`, but had no parameter or verification logic for `research_corpus`.
   - Tampered corpus documents or modified corpus manifests could go undetected during lineage auditing if caller passed an altered corpus.
3. **Missing Research Corpus Interface at Promotion Gate:**
   - `PromotionGate.evaluate_for_promotion` accepted only `lineage_record` and `experiment_registry`. It could not accept or audit a `research_corpus` or `experiment_artifact`.
   - Verified corpus fingerprints were not recorded into `PromotionDecisionRecord.audit_evidence_references`.

---

## 5. Implementation Summary

To close these gaps while strictly maintaining backward compatibility, the following targeted changes were applied:

### 1. `candidate_improvement/provenance.py`
- **Imported** `HistoricalResearchCorpus` from `research.corpus.schema`.
- **Extended `create_candidate_proposal_from_experiment`:**
  - Added optional `research_corpus: HistoricalResearchCorpus | None = None` parameter.
  - Added strict type checking and validation that `research_corpus.manifest.version == experiment_definition.dataset_version` (raises `ValueError` on version mismatch).
  - Automatically incorporates `corpus_fingerprint` into `LineageRecord.artifact_fingerprints`.
- **Extended `verify_proposal_lineage`:**
  - Added optional `research_corpus: HistoricalResearchCorpus | None = None` parameter.
  - Added Section 5: validates corpus type, enforces `research_corpus.manifest.version == candidate.dataset_version`, checks `lineage_record.artifact_fingerprints` for `corpus_fingerprint`, and verifies exact SHA-256 match. Fails closed with explicit reasons on any mismatch or corruption.

### 2. `candidate_improvement/promotion_gate.py`
- **Extended `PromotionGate.evaluate_for_promotion`:**
  - Added optional `research_corpus: Any = None` and `experiment_artifact: Any = None` parameters.
  - In Section 3b, forwards `research_corpus` and `experiment_artifact` directly into `verify_proposal_lineage`.
  - On verification success, appends `corpus:<fingerprint[:16]>` to `decision.audit_evidence_references`.
  - Fails closed with `PROVENANCE_MISMATCH` if corpus fingerprint, version, or definition does not match.

### 3. `tests/research/test_research_and_experiment_lineage.py`
- Added 4 comprehensive new unit and integration tests:
  1. `test_research_corpus_direct_integration_and_version_mismatch`: Tests direct binding of `HistoricalResearchCorpus` into `create_candidate_proposal_from_experiment`, verifies artifact fingerprints, and confirms fail-closed `ValueError` on dataset version mismatch.
  2. `test_verify_proposal_lineage_detects_corrupted_research_corpus`: Tests that modifying document payloads or tampering with corpus content is caught by `verify_proposal_lineage`.
  3. `test_promotion_gate_with_research_corpus_integration_passes`: Verifies that `PromotionGate` evaluates candidate + lineage + research corpus, transitions to `PENDING_APPROVAL`, and records corpus reference in audit references.
  4. `test_promotion_gate_rejects_corrupted_research_corpus`: Verifies that `PromotionGate` blocks with `BLOCKED` and `PROVENANCE_MISMATCH` when provided a tampered corpus.

---

## 6. Empirical Validation Results

All tests were executed against `.venv/bin/python` using `pytest`.

### 6.1 Targeted Lineage & Integration Test Suite
Command: `.venv/bin/pytest tests/research/test_research_and_experiment_lineage.py -v`

| # | Test Name | Result | Duration | Scope Validated |
| :---: | :--- | :---: | :---: | :--- |
| 1 | `test_research_corpus_immutability_and_cryptographic_fingerprint` | **PASSED** | 0.05s | C01 Corpus SHA-256 fingerprint determinism and immutability |
| 2 | `test_research_out_of_sample_evaluation` | **PASSED** | 0.04s | C01 Point-in-time document temporal boundary isolation |
| 3 | `test_experiment_registry_persistence_and_tamper_detection` | **PASSED** | 0.06s | C03 Append-only JSONL registry and tamper detection |
| 4 | `test_lineage_record_generation_and_cryptographic_id` | **PASSED** | 0.03s | C03 LineageRecord canonical serialization and hash binding |
| 5 | `test_create_candidate_from_experiment_bridge` | **PASSED** | 0.05s | C01/C03 Bridge factory with candidate proposal generation |
| 6 | `test_verify_proposal_lineage_fail_closed_checks` | **PASSED** | 0.04s | Lineage verification fail-closed checks on tampered IDs |
| 7 | `test_promotion_gate_with_verified_lineage_passes` | **PASSED** | 0.06s | Phase 20 PromotionGate with verified LineageRecord |
| 8 | `test_promotion_gate_with_corrupted_lineage_fails_closed` | **PASSED** | 0.04s | PromotionGate fail-closed blocking on corrupted lineage |
| 9 | `test_promotion_gate_blocks_when_policy_requires_lineage_and_none_provided` | **PASSED** | 0.03s | PromotionGate policy enforcement (`require_lineage_verification`) |
| 10 | `test_research_corpus_direct_integration_and_version_mismatch` | **PASSED** | 0.05s | Direct corpus binding & fail-closed version mismatch check |
| 11 | `test_verify_proposal_lineage_detects_corrupted_research_corpus` | **PASSED** | 0.04s | Tampered corpus document detection in lineage verifier |
| 12 | `test_promotion_gate_with_research_corpus_integration_passes` | **PASSED** | 0.06s | End-to-end promotion gate acceptance with corpus evidence |
| 13 | `test_promotion_gate_rejects_corrupted_research_corpus` | **PASSED** | 0.04s | Promotion gate rejection of tampered research corpus |
| 14 | `test_live_broker_lock_integrity` | **PASSED** | 0.01s | Safety invariant: live broker locked throughout |
| **Total** | **All 14 Targeted Integration Tests** | **14 PASSED** | **1.08s** | **100% Pass Rate** |

### 6.2 Full Research & Candidate Improvement Regression Suite
Command: `.venv/bin/pytest tests/research/ tests/candidate_improvement/ -q`
- **Total Tests:** 341
- **Passed:** **341 passed** (0 failed, 0 skipped) in 8.02s

### 6.3 Desktop & Acceptance Regression Suite
Command: `.venv/bin/pytest tests/integration/test_roadmap_e2e_acceptance.py tests/desktop/test_snapshot_bridge.py tests/desktop/test_unified_desktop_shell.py tests/desktop/test_review_integration.py -q`
- **Total Tests:** 45
- **Passed:** **45 passed** (0 failed, 0 skipped) in 12.69s

---

## 7. Changed Files and Code Touchpoints

| File Path | Nature of Change | Impact Description |
| :--- | :--- | :--- |
| `candidate_improvement/provenance.py` | Implementation Extension | Added `research_corpus` parameter, version validation, automatic corpus fingerprint registration, and Section 5 corpus tamper auditing. |
| `candidate_improvement/promotion_gate.py` | Implementation Extension | Added `research_corpus` and `experiment_artifact` forwarding to `verify_proposal_lineage` and audit evidence recording. |
| `tests/research/test_research_and_experiment_lineage.py` | Test Suite Expansion | Added 4 new integration and fail-closed tests (14 tests total). |
| `docs/C01_C03_INTEGRATION_AUDIT_REPORT.md` | New Deliverable | Comprehensive audit and qualification report. |
| `docs/MASTER_ROADMAP_TRACKER.md` | Tracker Update | Reconciled C01 and C03 verification entries and test counts. |

---

## 8. Unresolved Risks and Next Dependency

- **Unresolved Risks:** None. All changes are backward compatible, observation-only, and strictly fail-closed.
- **Next Dependency:**
  - `Phase 08.5 Stage B`: Live session observation scheduled for Monday, October 26, 2026, 09:15–15:30 IST opening bell.
  - `Phase 08.6`: Operator Walkthrough & Operational Handover (awaiting explicit user authorization).

