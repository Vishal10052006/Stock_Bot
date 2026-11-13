"""Deterministic promotion gate for candidate strategy improvements.

Module: C06 / E05 — Strategy Comparison and Promotion Gate & Safe Release Gate
Phase: 20 — Promotion Governance & Champion/Challenger Controller

Evaluates candidate evidence against the authoritative champion baseline,
enforces strict lineage and validation integrity, and produces an immutable
decision record.

Strict boundary:
- Passing evaluation produces PENDING_APPROVAL; it never authorizes release.
- Live broker execution is strictly forbidden and never touched.
- Fails closed on any missing, altered, or contradictory evidence.
"""

from __future__ import annotations

from datetime import datetime, timezone
import uuid
from typing import Any, Mapping, Sequence

from experiments.lineage import LineageRecord

from .models import (
    CandidateComparisonReport,
    CandidateImprovementProposal,
    CandidateStatus,
    PromotionDecisionRecord,
    PromotionDecisionState,
    PromotionPolicy,
)


class PromotionGate:
    """Canonical promotion gate evaluating candidate proposals for governance review."""

    def __init__(
        self,
        policy: PromotionPolicy | None = None,
        store: Any = None,
        *,
        require_strict_production: bool = False,
    ) -> None:
        self.policy = policy or PromotionPolicy()
        self.store = store
        self.require_strict_production = require_strict_production

    @classmethod
    def create_production_gate(
        cls,
        store: Any = None,
        *,
        policy: PromotionPolicy | None = None,
        max_evaluation_age_days: float = 30.0,
        **kwargs: Any,
    ) -> PromotionGate:
        """Create a PromotionGate preconfigured for strict production governance."""
        from .models import create_production_promotion_policy
        prod_policy = policy or create_production_promotion_policy(
            max_evaluation_age_days=max_evaluation_age_days,
            **kwargs,
        )
        return cls(policy=prod_policy, store=store, require_strict_production=True)

    def evaluate_for_promotion(
        self,
        candidate: CandidateImprovementProposal,
        evaluation_report: CandidateComparisonReport,
        current_champion_version: str,
        expected_baseline_fingerprint: str,
        *,
        audit_references: Sequence[str] = (),
        lineage_record: LineageRecord | None = None,
        experiment_registry: Any = None,
        research_corpus: Any = None,
        experiment_artifact: Any = None,
        strategy_hypothesis: Any = None,
        store: Any = None,
        eval_time_utc: datetime | None = None,
        require_strict_policy: bool | None = None,
    ) -> PromotionDecisionRecord:
        """Evaluate a candidate proposal against its evaluation evidence.

        Returns an immutable PromotionDecisionRecord with state:
        - BLOCKED: On structural, lineage, leakage, or temporal violations.
        - REJECTED: On performance degradation, excessive drawdown, or failing OOS/WF.
        - PENDING_APPROVAL: On full compliance across all validation gates, requiring
          subsequent attributable human governance sign-offs.
        """
        if not isinstance(candidate, CandidateImprovementProposal):
            raise TypeError("candidate must be a CandidateImprovementProposal")
        if not isinstance(evaluation_report, CandidateComparisonReport):
            raise TypeError("evaluation_report must be a CandidateComparisonReport")
        if not isinstance(current_champion_version, str) or not current_champion_version.strip():
            raise ValueError("current_champion_version must be a non-empty string")
        if not isinstance(expected_baseline_fingerprint, str) or len(expected_baseline_fingerprint) != 64:
            raise ValueError("expected_baseline_fingerprint must be a 64-char SHA-256")

        blocking_reasons: list[str] = []
        validation_outcomes: dict[str, bool] = {}
        now_iso = datetime.now(timezone.utc).isoformat()
        decision_id = f"PROMO-{candidate.candidate_id}-{uuid.uuid4().hex[:8]}"

        proposed_champion_version = (
            candidate.strategy_version.strip()
            if candidate.strategy_version.strip()
            else f"{current_champion_version}-cand.{candidate.candidate_id}"
        )
        if proposed_champion_version == current_champion_version:
            proposed_champion_version = f"{current_champion_version}.1"

        # -------------------------------------------------------------
        # 0. Strict Production Policy Preconditions
        # -------------------------------------------------------------
        strict_enforced = (
            require_strict_policy
            if require_strict_policy is not None
            else (
                self.require_strict_production
                or self.policy.gate_policy_version == "promo_policy_v20.0_production"
            )
        )
        if strict_enforced:
            if self.policy.max_evaluation_age_days is None:
                blocking_reasons.append(
                    "STRICT_POLICY_VIOLATION: Production evaluation requires finite max_evaluation_age_days"
                )
            if not self.policy.require_persisted_evaluation:
                blocking_reasons.append(
                    "STRICT_POLICY_VIOLATION: Production evaluation requires require_persisted_evaluation=True"
                )

        # -------------------------------------------------------------
        # 1. Lifecycle Status Precondition
        # -------------------------------------------------------------
        status_valid = candidate.status is CandidateStatus.ELIGIBLE_FOR_REVIEW
        validation_outcomes["lifecycle_status_eligible"] = status_valid
        if not status_valid:
            blocking_reasons.append(
                f"LIFECYCLE_STATUS_INVALID: Candidate status is {candidate.status.value}, "
                f"must be {CandidateStatus.ELIGIBLE_FOR_REVIEW.value}"
            )

        # -------------------------------------------------------------
        # 2. Champion / Parent Lineage Match
        # -------------------------------------------------------------
        parent_valid = candidate.parent_version.strip() == current_champion_version.strip()
        validation_outcomes["parent_champion_matched"] = parent_valid
        if not parent_valid:
            blocking_reasons.append(
                f"PARENT_CHAMPION_MISMATCH: Candidate parent '{candidate.parent_version}' "
                f"does not match current champion '{current_champion_version}'"
            )

        # -------------------------------------------------------------
        # 3. Complete Lineage & Provenance Integrity
        # -------------------------------------------------------------
        lineage_fields = {
            "dataset_version": candidate.dataset_version,
            "feature_version": candidate.feature_version,
            "model_version": candidate.model_version,
            "strategy_version": candidate.strategy_version,
            "experiment_id": candidate.experiment_id,
        }
        lineage_complete = all(isinstance(v, str) and v.strip() for v in lineage_fields.values())
        if not candidate.source_evidence_ids or not candidate.source_trade_ids:
            lineage_complete = False

        validation_outcomes["lineage_complete"] = lineage_complete
        if not lineage_complete:
            missing = [k for k, v in lineage_fields.items() if not (isinstance(v, str) and v.strip())]
            if not candidate.source_evidence_ids:
                missing.append("source_evidence_ids")
            if not candidate.source_trade_ids:
                missing.append("source_trade_ids")
            blocking_reasons.append(f"INCOMPLETE_LINEAGE: Missing provenance fields: {', '.join(missing)}")

        # -------------------------------------------------------------
        # 3b. Cryptographic Lineage & Experiment Registry Audit
        # -------------------------------------------------------------
        if self.policy.require_research_corpus and research_corpus is None:
            validation_outcomes["research_corpus_verified"] = False
            blocking_reasons.append("PROVENANCE_MISSING: Promotion policy requires verified research corpus, but none was provided")

        if self.policy.require_experiment_artifact and experiment_artifact is None:
            validation_outcomes["experiment_artifact_verified"] = False
            blocking_reasons.append("PROVENANCE_MISSING: Promotion policy requires verified experiment artifact, but none was provided")

        if getattr(self.policy, "require_hypothesis", False) and strategy_hypothesis is None:
            validation_outcomes["strategy_hypothesis_verified"] = False
            blocking_reasons.append("PROVENANCE_MISSING: Promotion policy requires verified strategy hypothesis, but none was provided")

        if lineage_record is not None or research_corpus is not None or experiment_artifact is not None or strategy_hypothesis is not None:
            from .provenance import verify_proposal_lineage
            prov_res = verify_proposal_lineage(
                candidate,
                lineage_record=lineage_record,
                experiment_artifact=experiment_artifact,
                experiment_registry=experiment_registry,
                research_corpus=research_corpus,
                strategy_hypothesis=strategy_hypothesis,
            )
            validation_outcomes["lineage_provenance_verified"] = prov_res.is_valid
            if not prov_res.is_valid:
                for reason in prov_res.reasons:
                    blocking_reasons.append(f"PROVENANCE_MISMATCH: {reason}")
            else:
                if lineage_record and lineage_record.lineage_id:
                    audit_references = tuple(audit_references) + (lineage_record.lineage_id,)
                if research_corpus and hasattr(research_corpus, "fingerprint"):
                    audit_references = tuple(audit_references) + (f"corpus:{research_corpus.fingerprint[:16]}",)
                if experiment_artifact and hasattr(experiment_artifact, "fingerprint"):
                    audit_references = tuple(audit_references) + (f"artifact:{experiment_artifact.fingerprint[:16]}",)
                if strategy_hypothesis and hasattr(strategy_hypothesis, "hypothesis_id"):
                    audit_references = tuple(audit_references) + (f"hypothesis:{strategy_hypothesis.hypothesis_id}",)
                if strategy_hypothesis and hasattr(strategy_hypothesis, "fingerprint"):
                    audit_references = tuple(audit_references) + (f"hypo:{strategy_hypothesis.fingerprint()[:16]}",)
        elif self.policy.require_lineage_verification:
            validation_outcomes["lineage_provenance_verified"] = False
            blocking_reasons.append("PROVENANCE_MISSING: Promotion policy requires verified lineage, but none was provided")

        # -------------------------------------------------------------
        # 4. Evidence Fingerprint Binding
        # -------------------------------------------------------------
        cand_fp_match = (
            evaluation_report.candidate_fingerprint == candidate.fingerprint
            or evaluation_report.candidate_fingerprint
            == candidate.with_status(
                CandidateStatus.PROPOSED,
                rejection_reasons=(),
                validation_fingerprints=(),
            ).fingerprint
        )
        base_fp_match = (
            evaluation_report.baseline_fingerprint == expected_baseline_fingerprint
            and candidate.baseline_strategy_fingerprint == expected_baseline_fingerprint
        )
        report_id_match = evaluation_report.candidate_id == candidate.candidate_id

        validation_outcomes["candidate_fingerprint_bound"] = cand_fp_match
        validation_outcomes["baseline_fingerprint_bound"] = base_fp_match
        validation_outcomes["candidate_id_matched"] = report_id_match

        if not cand_fp_match:
            blocking_reasons.append("FINGERPRINT_MISMATCH: Evaluation report candidate fingerprint does not match proposal")
        if not base_fp_match:
            blocking_reasons.append("BASELINE_MISMATCH: Baseline fingerprint does not match expected champion")
        if not report_id_match:
            blocking_reasons.append("IDENTITY_MISMATCH: Evaluation report candidate ID differs from proposal")

        # -------------------------------------------------------------
        # 4b. Persisted Evaluation Provenance & Anti-Tampering Check
        # -------------------------------------------------------------
        effective_store = store if store is not None else self.store
        persisted_report = None
        effective_created_at = evaluation_report.created_at

        if effective_store is not None:
            persisted_report = effective_store.get_evaluation(candidate.candidate_id)
            if persisted_report is None:
                if self.policy.require_persisted_evaluation:
                    validation_outcomes["evaluation_persisted"] = False
                    blocking_reasons.append(
                        "EVALUATION_NOT_PERSISTED: Persisted evaluation report required by promotion policy but not found in store"
                    )
            else:
                validation_outcomes["evaluation_persisted"] = True
                if persisted_report.fingerprint != evaluation_report.fingerprint:
                    validation_outcomes["evaluation_fingerprint_bound"] = False
                    blocking_reasons.append(
                        f"EVALUATION_FINGERPRINT_MISMATCH: Persisted evaluation fingerprint '{persisted_report.fingerprint}' does not match submitted report fingerprint '{evaluation_report.fingerprint}'"
                    )
                else:
                    validation_outcomes["evaluation_fingerprint_bound"] = True

                if persisted_report.created_at != evaluation_report.created_at:
                    validation_outcomes["evaluation_provenance_verified"] = False
                    blocking_reasons.append(
                        f"TIMESTAMP_TAMPERING: Submitted evaluation report created_at '{evaluation_report.created_at}' does not match persisted record '{persisted_report.created_at}'"
                    )
                else:
                    validation_outcomes["evaluation_provenance_verified"] = True

                # The persisted report is the authoritative source for evaluation timestamp
                effective_created_at = persisted_report.created_at
        elif self.policy.require_persisted_evaluation:
            validation_outcomes["evaluation_persisted"] = False
            blocking_reasons.append(
                "EVALUATION_NOT_PERSISTED: Persisted evaluation report required by promotion policy but store was not provided"
            )

        # -------------------------------------------------------------
        # 4c. Evaluation-Report Freshness Verification
        # -------------------------------------------------------------
        if self.policy.max_evaluation_age_days is None:
            # Historical research and replay compatibility preserved
            validation_outcomes["evaluation_freshness_enforced"] = False
        else:
            validation_outcomes["evaluation_freshness_enforced"] = True
            ts_str = effective_created_at
            if not isinstance(ts_str, str) or not ts_str.strip():
                validation_outcomes["evaluation_freshness_verified"] = False
                blocking_reasons.append(
                    "MISSING_EVALUATION_TIMESTAMP: Evaluation report does not have a created_at timestamp"
                )
            else:
                try:
                    eval_dt = datetime.fromisoformat(ts_str.strip())
                except Exception as exc:
                    validation_outcomes["evaluation_freshness_verified"] = False
                    blocking_reasons.append(
                        f"INVALID_EVALUATION_TIMESTAMP: Cannot parse evaluation created_at '{ts_str}': {exc}"
                    )
                    eval_dt = None

                if eval_dt is not None:
                    if eval_dt.tzinfo is None or eval_dt.utcoffset() is None:
                        validation_outcomes["evaluation_freshness_verified"] = False
                        blocking_reasons.append(
                            f"NAIVE_EVALUATION_TIMESTAMP: Evaluation report created_at '{ts_str}' is timezone-naive; timezone-aware ISO-8601 required"
                        )
                    else:
                        eval_dt_utc = eval_dt.astimezone(timezone.utc)
                        now_check_utc = (
                            eval_time_utc.astimezone(timezone.utc)
                            if eval_time_utc is not None
                            else datetime.now(timezone.utc)
                        )
                        delta_seconds = (now_check_utc - eval_dt_utc).total_seconds()
                        max_skew = self.policy.max_clock_skew_seconds

                        if delta_seconds < -max_skew:
                            validation_outcomes["evaluation_freshness_verified"] = False
                            blocking_reasons.append(
                                f"FUTURE_DATED_EVALUATION_REPORT: Evaluation report timestamp '{ts_str}' is {-delta_seconds:.1f}s in the future, exceeding clock skew tolerance ({max_skew:.1f}s)"
                            )
                        else:
                            effective_age_seconds = max(0.0, delta_seconds)
                            max_age_seconds = self.policy.max_evaluation_age_days * 86400.0
                            if effective_age_seconds > max_age_seconds:
                                validation_outcomes["evaluation_freshness_verified"] = False
                                blocking_reasons.append(
                                    f"EVALUATION_REPORT_EXPIRED: Evaluation report age {effective_age_seconds:.1f}s exceeds maximum allowed age {max_age_seconds:.1f}s ({self.policy.max_evaluation_age_days} days)"
                                )
                            else:
                                validation_outcomes["evaluation_freshness_verified"] = True

        # -------------------------------------------------------------
        # 5. Core Validation Gates (Leakage, OOS, Walk-Forward, Sample Size)
        # -------------------------------------------------------------
        validation_outcomes["leakage_audit_passed"] = evaluation_report.leakage_passed
        validation_outcomes["out_of_sample_passed"] = evaluation_report.oos_passed
        validation_outcomes["walk_forward_passed"] = evaluation_report.walk_forward_passed
        validation_outcomes["sample_size_passed"] = evaluation_report.sample_size_passed

        if not evaluation_report.leakage_passed:
            blocking_reasons.append("LEAKAGE_AUDIT_FAILED: Dataset or model contains look-ahead/leakage contamination")
        if not evaluation_report.oos_passed:
            blocking_reasons.append("OUT_OF_SAMPLE_FAILED: Failed out-of-sample performance evaluation")
        if not evaluation_report.walk_forward_passed:
            blocking_reasons.append("WALK_FORWARD_FAILED: Failed chronological walk-forward fold consistency")
        if not evaluation_report.sample_size_passed:
            blocking_reasons.append("SAMPLE_SIZE_INSUFFICIENT: Number of evaluated trades is below threshold")

        if evaluation_report.decision is not CandidateStatus.ELIGIBLE_FOR_REVIEW:
            blocking_reasons.append(
                f"EVALUATION_DECISION_NOT_ELIGIBLE: Report decision is {evaluation_report.decision.value}"
            )
        if evaluation_report.rejection_reasons:
            blocking_reasons.extend(
                f"REPORT_REJECTION:{r}" for r in evaluation_report.rejection_reasons
            )

        # -------------------------------------------------------------
        # 6. Quantitative Net Performance & Risk Gate
        # -------------------------------------------------------------
        c_m = evaluation_report.candidate_metrics
        b_m = evaluation_report.baseline_metrics

        net_pnl_improved = c_m.net_pnl > b_m.net_pnl
        validation_outcomes["net_pnl_improved"] = net_pnl_improved
        if not net_pnl_improved:
            blocking_reasons.append(
                f"NET_PERFORMANCE_DEGRADED: Candidate net PnL ({c_m.net_pnl:.4f}) <= baseline ({b_m.net_pnl:.4f})"
            )

        dd_within_limit = c_m.max_drawdown <= self.policy.max_paper_drawdown_limit
        validation_outcomes["drawdown_within_limit"] = dd_within_limit
        if not dd_within_limit:
            blocking_reasons.append(
                f"MAX_DRAWDOWN_EXCEEDED: Candidate max drawdown ({c_m.max_drawdown:.4f}) "
                f"> limit ({self.policy.max_paper_drawdown_limit:.4f})"
            )

        dd_deg = c_m.max_drawdown - b_m.max_drawdown
        dd_tolerance_ok = dd_deg <= self.policy.max_drawdown_degradation_tolerance
        validation_outcomes["drawdown_degradation_tolerable"] = dd_tolerance_ok
        if not dd_tolerance_ok:
            blocking_reasons.append(
                f"DRAWDOWN_DEGRADATION_EXCESSIVE: Candidate drawdown degradation ({dd_deg:.4f}) "
                f"> tolerance ({self.policy.max_drawdown_degradation_tolerance:.4f})"
            )

        # -------------------------------------------------------------
        # 7. Final State Determination
        # -------------------------------------------------------------
        # Distinguish BLOCKED (structural, integrity, leakage) vs REJECTED (financial, drawdown)
        is_blocked = any(
            r.startswith("LIFECYCLE_STATUS_INVALID")
            or r.startswith("PARENT_CHAMPION_MISMATCH")
            or r.startswith("INCOMPLETE_LINEAGE")
            or r.startswith("FINGERPRINT_MISMATCH")
            or r.startswith("BASELINE_MISMATCH")
            or r.startswith("IDENTITY_MISMATCH")
            or r.startswith("LEAKAGE_AUDIT_FAILED")
            or r.startswith("PROVENANCE_MISMATCH")
            or r.startswith("PROVENANCE_MISSING")
            or r.startswith("EVALUATION_NOT_PERSISTED")
            or r.startswith("EVALUATION_FINGERPRINT_MISMATCH")
            or r.startswith("TIMESTAMP_TAMPERING")
            or r.startswith("MISSING_EVALUATION_TIMESTAMP")
            or r.startswith("INVALID_EVALUATION_TIMESTAMP")
            or r.startswith("NAIVE_EVALUATION_TIMESTAMP")
            or r.startswith("FUTURE_DATED_EVALUATION_REPORT")
            or r.startswith("EVALUATION_REPORT_EXPIRED")
            or r.startswith("STRICT_POLICY_VIOLATION")
            for r in blocking_reasons
        )

        if is_blocked:
            decision_state = PromotionDecisionState.BLOCKED
        elif blocking_reasons:
            decision_state = PromotionDecisionState.REJECTED
        else:
            decision_state = PromotionDecisionState.PENDING_APPROVAL

        return PromotionDecisionRecord(
            decision_id=decision_id,
            candidate_id=candidate.candidate_id,
            proposed_champion_version=proposed_champion_version,
            baseline_version=current_champion_version,
            baseline_fingerprint=expected_baseline_fingerprint,
            candidate_fingerprint=candidate.fingerprint,
            evaluation_fingerprint=evaluation_report.fingerprint,
            decision_state=decision_state,
            validation_outcomes=validation_outcomes,
            blocking_reasons=tuple(blocking_reasons),
            required_approval_roles=self.policy.required_roles if decision_state is PromotionDecisionState.PENDING_APPROVAL else (),
            approvals=(),
            gate_policy_version=self.policy.gate_policy_version,
            audit_evidence_references=tuple(audit_references) + (evaluation_report.fingerprint,),
            created_at=now_iso,
            decided_by="PromotionGate",
        )

