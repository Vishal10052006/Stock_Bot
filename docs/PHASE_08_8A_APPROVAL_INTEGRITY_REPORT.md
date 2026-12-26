# STOCK_BOT — PHASE 08.8A: HUMAN APPROVAL SIGNATURE INTEGRITY REPORT

**Document Version:** 1.0.0  
**Phase:** 08.8A — Human Approval Signature Integrity Fix & Qualification  
**Date of Audit & Implementation:** Sunday, October 25, 2026  
**Auditor & Test Engineer:** Senior Quantitative Software Architect & Security Test Engineer  
**Branch:** `feat/module1-paper-evidence-integrity`  
**Execution Authority Mode:** `OBSERVATION_ONLY` (`STOCK_BOT_LIVE_BROKER_ENABLED=false`)  
**Holdout Guard Status:** `SEALED_PRISTINE` (Partition 4 strictly untouched)  
**Executive Verdict:** **VERIFIED FIX & ADVERSARIAL PASS — ZERO REGRESSIONS**  

---

## 1. Executive Summary

Phase 08.8A implements and empirically qualifies a minimal, strictly fail-closed production fix for human-approval signature verification across the STOCK_BOT Strategy Lab governance boundary (`NEW UPDATED ROADMAP.pdf`, Groups C and E).

Following the Phase 08.8 security audit findings, which revealed that [`ChampionController.apply_human_approvals()`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/candidate_improvement/champion_controller.py#L96-L173) verified field bindings (candidate fingerprint, evaluation fingerprint, reviewer roles, distinct reviewers, staleness) without independently verifying that `approval.signature == sha256(canonical_payload)`, this phase:
1. Implemented independent cryptographic signature recalculation and verification on [`HumanApproval`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/candidate_improvement/models.py#L358-L435) and inside `ChampionController.apply_human_approvals()`.
2. Qualified the fix with 9 focused adversarial tests covering valid approvals, candidate/evaluation fingerprint tampering, reviewer identity/role mutation, forged signatures, malformed signatures, approval replay, duplicate reviewers, and approval expiration.
3. Expanded the adversarial suite in [`tests/research/test_governance_security_boundary.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/tests/research/test_governance_security_boundary.py) from 11 to 20 tests (100% pass rate in 1.27s).
4. Verified zero regressions across 370 research/candidate tests (8.30s) and 45 desktop/acceptance tests (12.75s).
5. Documented the cryptographic trust model boundaries and thoroughly evaluated the evaluation-report staleness policy trade-offs (leaving the policy threshold unresolved for operator decision, as instructed).

---

## 2. Mandatory Safety Invariants Verification

All mandatory safety invariants were formally verified before implementation, during test execution, and upon completion:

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

## 3. Minimal Production Fix Implementation

### 3.1 Canonical Signing Contract
The canonical signing contract in `HumanApproval` covers 9 mandatory fields sorted lexicographically with compact JSON serialization:
```json
{
  "approval_id": "<str>",
  "approved_at": "<ISO-8601 UTC>",
  "candidate_fingerprint": "<64-char hex>",
  "candidate_id": "<str>",
  "evaluation_fingerprint": "<64-char hex>",
  "notes": "<str>",
  "release_intent": "<str>",
  "reviewer_id": "<str>",
  "reviewer_role": "<str>"
}
```

### 3.2 Code Changes in `candidate_improvement/models.py`
In [`candidate_improvement/models.py`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/candidate_improvement/models.py#L400-L435):
1. Added helper `compute_signature(self) -> str` to deterministically recompute the SHA-256 digest of the canonical payload.
2. Added helper `is_signature_valid(self) -> bool` to verify that `self.signature` is a 64-character lowercase hex string and matches `self.compute_signature()`.
3. In `HumanApproval.__post_init__`:
   - If `not self.signature`: auto-computes `object.__setattr__(self, "signature", self.compute_signature())`.
   - If `self.signature`: enforces that it is a valid 64-char lowercase SHA-256 hex string and strictly asserts `self.signature == self.compute_signature()`. Passing a forged or mismatched signature raises `ValueError("signature does not match canonical approval payload")`.

### 3.3 Code Changes in `candidate_improvement/champion_controller.py`
In [`candidate_improvement/champion_controller.py:96-120`](file:///home/vishal-rajbans/STOCK_MODEL/Stock_Bot/candidate_improvement/champion_controller.py#L96-L120):
Inside `ChampionController.apply_human_approvals()`:
```python
        for approval in approvals:
            if not isinstance(approval, HumanApproval):
                raise TypeError("approvals must contain HumanApproval instances")

            # Verify cryptographic signature integrity against canonical approval payload
            if not approval.signature or len(approval.signature) != 64 or any(c not in "0123456789abcdef" for c in approval.signature):
                raise GovernanceApprovalError(
                    f"Approval '{approval.approval_id}' has a missing or malformed cryptographic signature."
                )
            if hasattr(approval, "is_signature_valid") and not approval.is_signature_valid():
                raise GovernanceApprovalError(
                    f"Approval '{approval.approval_id}' signature verification failed: "
                    "Cryptographic signature does not match approval payload."
                )
            elif hasattr(approval, "compute_signature") and approval.signature != approval.compute_signature():
                raise GovernanceApprovalError(
                    f"Approval '{approval.approval_id}' signature verification failed: "
                    "Cryptographic signature does not match approval payload."
                )
```

---

## 4. Cryptographic Trust Model & Remaining Boundaries

> [!WARNING]
> **Cryptographic Trust Model Limitation:**
> The `HumanApproval.signature` contract implemented in the repository is an **unkeyed SHA-256 digest of the canonical JSON approval payload**.
> - **What it proves:** Strict payload integrity and tamper detection. If any field in the approval (`candidate_fingerprint`, `evaluation_fingerprint`, `reviewer_id`, `reviewer_role`, `approved_at`, `notes`) is altered after generation, the signature verification fails closed.
> - **What it does NOT prove:** Non-repudiation or cryptographic authentication of the human reviewer. Because it uses unkeyed SHA-256 rather than asymmetric digital signatures (e.g. Ed25519, RSA, or X.509 PKI) or an HMAC with private keys, any party with access to the code can compute the hash for any reviewer identity.
> - **Architecture Recommendation:** Introducing true non-repudiation requires an external Identity Provider, hardware security tokens (e.g. FIDO2 / YubiKey), or an asymmetric key-management service (KMS). In compliance with the instruction not to introduce an improvised cryptographic scheme, the SHA-256 digest is maintained as an auditable payload-consistency verification mechanism.

---

## 5. Evaluation-Report Staleness Policy Investigation

In accordance with Phase 08.8A instructions, **no expiration default was added to `PromotionPolicy`**. The investigation findings and trade-offs are documented below:

### 5.1 Existing Timestamp Semantics
- `CandidateComparisonReport` records `created_at` as a timezone-aware ISO-8601 string.
- `PromotionPolicy` enforces `max_approval_age_hours: float = 24.0` on `HumanApproval.approved_at`.
- However, `PromotionPolicy` does not define `max_evaluation_age_hours` or `max_evaluation_age_days`.
- Consequently, `PromotionGate` evaluates reports regardless of age as long as the champion baseline fingerprint matches.

### 5.2 Existing Controls Constraining Report Reuse
Even without an explicit timestamp expiry on evaluation reports, report reuse is constrained by:
1. **Champion Baseline Fingerprint Binding (`base_fp_match`):** If the production baseline changes (e.g. baseline strategy config is modified, parameters updated, or champion rolled over), `expected_baseline_fingerprint != evaluation_report.baseline_fingerprint`, blocking the report immediately.
2. **Attributable Dual-Authorization Horizon:** Human approvals expire after 24 hours (`max_approval_age_hours = 24.0`). Reviewers must inspect the report within 24 hours of signing.
3. **Evidence Fingerprint Binding:** The report's hash is bound to the candidate proposal and lineage record.
4. **Paper-Controlled Release Boundary:** Promoted candidates enter paper trading (`PAPER_CONTROLLED`) under continuous regression monitoring (`evaluate_release_health`), not live broker execution.

### 5.3 Trade-offs: Configurable Expiry vs Indefinite Validity
- **Configurable Expiry (e.g. 14–30 Days):**
  - *Advantage:* Mitigates macro-regime drift. A backtest run during a low-volatility trending regime may lose predictive power if reviewed 3 months later during a high-volatility crisis regime.
  - *Disadvantage:* Disqualifies long-running qualification workflows or compute-heavy walk-forward studies that take weeks to complete and review.
- **Indefinite Validity (Current Behavior):**
  - *Advantage:* Supports reproducible historical research and archival candidate comparisons where market dataset versions are frozen and immutable.
  - *Disadvantage:* Relies entirely on human governance to notice that market conditions have changed since evaluation.

### 5.4 Evidence Needed for Future Policy Decision
To establish a defensible expiration policy, the quantitative research team should evaluate:
1. Maximum allowable lag between causal cutoff (`candidate.causal_cutoff`) and paper release.
2. Regime shift velocity across NSE historical partitions (e.g. average duration of low-volatility vs high-volatility regimes).
3. Operator consensus on whether evaluation re-runs should be required if a candidate is not approved within 14, 30, or 60 days.

*Status: Unresolved pending operator and quantitative research decision.*

---

## 6. Empirical Test Execution & Results

### 6.1 Focused Security Boundary Suite (20 Tests)
Command: `.venv/bin/pytest tests/research/test_governance_security_boundary.py -v`

```
tests/research/test_governance_security_boundary.py::test_sec_01_candidate_parameter_tampering_after_evaluation_is_rejected PASSED [  5%]
tests/research/test_governance_security_boundary.py::test_sec_02_evaluation_report_substitution_across_candidates_is_rejected PASSED [ 10%]
tests/research/test_governance_security_boundary.py::test_sec_03_rejected_candidate_cannot_be_promoted_by_mutating_lifecycle_status PASSED [ 15%]
tests/research/test_governance_security_boundary.py::test_sec_04_mutating_human_approval_payload_after_signing_is_rejected PASSED [ 20%]
tests/research/test_governance_security_boundary.py::test_sec_05_human_approvals_cannot_be_replayed_across_candidates_or_decisions PASSED [ 25%]
tests/research/test_governance_security_boundary.py::test_sec_06_pending_approval_decision_cannot_be_released_to_paper_without_approval PASSED [ 30%]
tests/research/test_governance_security_boundary.py::test_sec_07_live_broker_lock_enforcement_cannot_be_bypassed PASSED [ 35%]
tests/research/test_governance_security_boundary.py::test_sec_08_missing_research_corpus_or_artifact_rejected_when_strict_policy_requires PASSED [ 40%]
tests/research/test_governance_security_boundary.py::test_investigate_01_evaluation_reports_persistence_not_checked_by_gate PASSED [ 45%]
tests/research/test_governance_security_boundary.py::test_investigate_02_approval_signature_integrity_and_tamper_gap PASSED [ 50%]
tests/research/test_governance_security_boundary.py::test_phase08_8a_valid_unchanged_approval_accepted PASSED [ 55%]
tests/research/test_governance_security_boundary.py::test_phase08_8a_candidate_fingerprint_mutation_after_signing_rejected PASSED [ 60%]
tests/research/test_governance_security_boundary.py::test_phase08_8a_evaluation_fingerprint_mutation_after_signing_rejected PASSED [ 65%]
tests/research/test_governance_security_boundary.py::test_phase08_8a_reviewer_identity_or_role_mutation_after_signing_rejected PASSED [ 70%]
tests/research/test_governance_security_boundary.py::test_phase08_8a_signature_string_forgery_rejected PASSED [ 75%]
tests/research/test_governance_security_boundary.py::test_phase08_8a_missing_or_malformed_signatures_rejected PASSED [ 80%]
tests/research/test_governance_security_boundary.py::test_phase08_8a_approval_replay_against_another_candidate_rejected PASSED [ 85%]
tests/research/test_governance_security_boundary.py::test_phase08_8a_duplicate_reviewers_or_missing_roles_rejected PASSED [ 90%]
tests/research/test_governance_security_boundary.py::test_phase08_8a_expired_approvals_rejected PASSED [ 95%]
tests/research/test_governance_security_boundary.py::test_investigate_03_report_staleness_not_gated_by_policy PASSED [100%]

============================== 20 passed in 1.27s ==============================
```

### 6.2 Lineage Qualification Suite (23 Tests)
Command: `.venv/bin/pytest tests/research/test_research_and_experiment_lineage.py -v`
```
============================== 23 passed in 1.08s ==============================
```

### 6.3 Full Research & Candidate Regression Suite (370 Tests)
Command: `.venv/bin/pytest tests/candidate_improvement/ tests/research/ -q`
```
370 passed in 8.30s
```

### 6.4 Desktop & Integration Regression Suite (45 Tests)
Command: `.venv/bin/pytest tests/integration/test_roadmap_e2e_acceptance.py tests/desktop/test_snapshot_bridge.py tests/desktop/test_unified_desktop_shell.py tests/desktop/test_review_integration.py -q`
```
45 passed in 12.75s
```

### 6.5 Arithmetic Test Reconciliation
| Suite | Baseline Count | Phase 08.8A Count | Delta | Status |
| :--- | :--- | :--- | :--- | :--- |
| `test_governance_security_boundary.py` | 11 | 20 | +9 | **ALL PASSED** |
| `test_research_and_experiment_lineage.py` | 23 | 23 | 0 | **ALL PASSED** |
| `tests/candidate_improvement/ tests/research/` | 361 | 370 | +9 | **ALL PASSED** |
| Desktop & Integration Suites | 45 | 45 | 0 | **ALL PASSED** |
| **Total Unique Tests Evaluated** | **406** | **415** | **+9** | **ALL PASSED** |
| **Total Test Invocations** | **440** | **458** | **+18** | **ALL PASSED** |

Zero test failures. Zero regressions.

---

## 7. Stop Condition & Next Steps

Phase 08.8A implementation, qualification, report, and tracker update are complete.
In accordance with instructions:
- Production code was modified only for the minimal human-approval signature verification fix.
- No live broker trading or orders were executed.
- Partition 4 remains `SEALED_PRISTINE` and untouched.
- Evaluation-report expiration policy remains documented and unresolved for operator decision.
- Monday's Phase 08.5 Stage B live-feed observation remains pending for Monday opening bell (October 26, 2026, 09:15 IST).
- Phase 08.9 has not been initiated.

