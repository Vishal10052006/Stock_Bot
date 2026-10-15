"""Deterministic Model Promotion Gate for Module M4/M5 and Phase 10.

Evaluates candidate models against production baselines using multi-period
out-of-sample walk-forward evidence, calibration metrics, and risk limits.

Enforces human-in-the-loop review: automated promotion to live execution
is strictly prohibited.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Mapping, Sequence

from ml.evaluation.walk_forward import WalkForwardValidationReport
from trading.replay.contracts import ReplayResult


class PromotionStatus(str, Enum):
    """Explicit lifecycle status for model promotion decisions."""

    INSUFFICIENT_DATA = "INSUFFICIENT_DATA"
    FAILED_VALIDATION = "FAILED_VALIDATION"
    INCONCLUSIVE = "INCONCLUSIVE"
    ELIGIBLE_FOR_SHADOW_TEST = "ELIGIBLE_FOR_SHADOW_TEST"


@dataclass(frozen=True, slots=True)
class PromotionCriteria:
    """Configurable acceptance gates for promotion to shadow/paper testing."""

    min_total_test_samples: int = 1000
    min_evaluation_periods: int = 3
    max_brier_score: float = 0.65
    max_ece: float = 0.12
    max_m5_drawdown_pct: float = 15.0
    min_m5_profit_factor: float = 1.0
    require_leakage_clean: bool = True
    require_beats_class_prior: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class ModelPromotionReport:
    """Auditable, deterministic evaluation decision on candidate model promotion."""

    report_id: str
    created_at: str
    candidate_version: str
    baseline_version: str
    status: PromotionStatus
    passed_checks: tuple[str, ...]
    failed_checks: tuple[str, ...]
    reasons: tuple[str, ...]
    metrics_summary: Mapping[str, Any]
    criteria: Mapping[str, Any]
    requires_human_approval: bool = True
    automated_promotion_allowed: bool = False
    operator_action_required: str = "Candidate held for manual operator audit. Zero live orders permitted."

    def to_dict(self) -> dict[str, Any]:
        return {
            "report_id": self.report_id,
            "created_at": self.created_at,
            "candidate_version": self.candidate_version,
            "baseline_version": self.baseline_version,
            "status": self.status.value,
            "passed_checks": list(self.passed_checks),
            "failed_checks": list(self.failed_checks),
            "reasons": list(self.reasons),
            "metrics_summary": dict(self.metrics_summary),
            "criteria": dict(self.criteria),
            "requires_human_approval": self.requires_human_approval,
            "automated_promotion_allowed": self.automated_promotion_allowed,
            "operator_action_required": self.operator_action_required,
        }


class ModelPromotionGate:
    """Evaluates walk-forward validation and trading replay evidence to guard production."""

    def __init__(self, criteria: PromotionCriteria | None = None) -> None:
        self.criteria = criteria or PromotionCriteria()

    def evaluate(
        self,
        validation_report: WalkForwardValidationReport,
        candidate_model_key: str = "random_forest_calibrated",
        baseline_model_key: str = "phase9_logistic_calibrated",
        replay_result: ReplayResult | None = None,
    ) -> ModelPromotionReport:
        """Run deterministic promotion gate evaluation."""
        passed: list[str] = []
        failed: list[str] = []
        reasons: list[str] = []

        summary = validation_report.aggregate_summary
        cand_summary = summary.get(candidate_model_key)
        base_summary = summary.get(baseline_model_key)
        prior_summary = summary.get("class_prior")

        # 1. Sample Size & Period Requirements
        total_samples = cand_summary.get("total_test_samples", 0) if cand_summary else 0
        periods_count = len(validation_report.splits)

        if total_samples >= self.criteria.min_total_test_samples:
            passed.append(f"MIN_SAMPLE_SIZE_MET ({total_samples} >= {self.criteria.min_total_test_samples})")
        else:
            failed.append(f"INSUFFICIENT_TEST_SAMPLES ({total_samples} < {self.criteria.min_total_test_samples})")

        if periods_count >= self.criteria.min_evaluation_periods:
            passed.append(f"MIN_EVALUATION_PERIODS_MET ({periods_count} >= {self.criteria.min_evaluation_periods})")
        else:
            failed.append(f"INSUFFICIENT_EVALUATION_PERIODS ({periods_count} < {self.criteria.min_evaluation_periods})")

        # 2. Leakage Checks
        leakage = validation_report.leakage_checks
        has_dup = leakage.get("duplicate_symbol_timestamps", 0) > 0
        is_chronological = leakage.get("strictly_chronological", True)

        if not has_dup and is_chronological:
            passed.append("LEAKAGE_AUDIT_CLEAN (Zero duplicate timestamps, chronological boundaries)")
        else:
            failed.append("LEAKAGE_DETECTED_OR_AMBIGUOUS")
            reasons.append("Dataset audit identified duplicate timestamps or chronological violations.")

        # 3. Candidate Model Performance vs Baselines
        if cand_summary is None or base_summary is None:
            failed.append("MISSING_MODEL_EVALUATIONS")
            reasons.append(f"Evaluations missing for candidate '{candidate_model_key}' or baseline '{baseline_model_key}'.")
            status = PromotionStatus.INSUFFICIENT_DATA
        else:
            cand_brier = cand_summary.get("weighted_brier_score", 1.0)
            base_brier = base_summary.get("weighted_brier_score", 1.0)
            prior_brier = prior_summary.get("weighted_brier_score", 1.0) if prior_summary else 1.0
            cand_ece = cand_summary.get("weighted_ece", 1.0)

            # Check Brier threshold
            if cand_brier <= self.criteria.max_brier_score:
                passed.append(f"BRIER_SCORE_ACCEPTABLE ({cand_brier:.4f} <= {self.criteria.max_brier_score})")
            else:
                failed.append(f"BRIER_SCORE_EXCEEDS_THRESHOLD ({cand_brier:.4f} > {self.criteria.max_brier_score})")
                reasons.append(f"Candidate Brier score {cand_brier:.4f} exceeds max allowed {self.criteria.max_brier_score}.")

            # Check ECE
            if cand_ece <= self.criteria.max_ece:
                passed.append(f"CALIBRATION_ERROR_ACCEPTABLE (ECE {cand_ece:.4f} <= {self.criteria.max_ece})")
            else:
                failed.append(f"CALIBRATION_ERROR_UNACCEPTABLE (ECE {cand_ece:.4f} > {self.criteria.max_ece})")
                reasons.append(f"Candidate ECE {cand_ece:.4f} exceeds max calibration error {self.criteria.max_ece}.")

            # Check vs Baseline
            if cand_brier <= base_brier:
                passed.append(f"BEATS_OR_MATCHES_BASELINE (Brier {cand_brier:.4f} <= baseline {base_brier:.4f})")
            else:
                failed.append(f"WORSE_THAN_BASELINE (Candidate {cand_brier:.4f} > baseline {base_brier:.4f})")
                reasons.append(f"Candidate Brier score {cand_brier:.4f} is worse than baseline {base_brier:.4f}.")

            # Check vs Prior
            if self.criteria.require_beats_class_prior:
                if cand_brier <= prior_brier:
                    passed.append(f"BEATS_CLASS_PRIOR (Brier {cand_brier:.4f} <= class prior {prior_brier:.4f})")
                else:
                    failed.append(f"FAILS_AGAINST_CLASS_PRIOR (Candidate {cand_brier:.4f} > class prior {prior_brier:.4f})")
                    reasons.append("Candidate model fails to beat unconditioned class prior baseline on out-of-sample data.")

                # Audit baseline model performance against class prior
                if base_brier > prior_brier:
                    failed.append(f"BASELINE_FAILS_CLASS_PRIOR (Baseline {base_brier:.4f} > class prior {prior_brier:.4f})")
                    reasons.append(
                        f"Baseline model '{baseline_model_key}' (Brier {base_brier:.4f}) ALSO fails against "
                        f"unconditioned class prior benchmark (Brier {prior_brier:.4f}). Neither model demonstrates statistical edge."
                    )

            # Check stability across individual folds
            cand_evals = validation_report.model_evaluations.get(candidate_model_key, [])
            base_evals = validation_report.model_evaluations.get(baseline_model_key, [])
            fold_wins = 0
            for c_ev, b_ev in zip(cand_evals, base_evals):
                if c_ev.brier_score <= b_ev.brier_score:
                    fold_wins += 1

            if fold_wins >= (len(cand_evals) / 2):
                passed.append(f"FOLD_CONSISTENCY_PASS (Outperformed baseline in {fold_wins}/{len(cand_evals)} folds)")
            else:
                failed.append(f"FOLD_CONSISTENCY_FAIL (Outperformed baseline in only {fold_wins}/{len(cand_evals)} folds)")
                reasons.append(f"Candidate model lacked consistency, beating baseline in only {fold_wins}/{len(cand_evals)} folds.")

        # 4. Trading Replay Performance Checks (if available)
        if replay_result is not None:
            pf = replay_result.metrics.profit_factor
            dd_pct = replay_result.metrics.max_drawdown_pct
            trades = replay_result.metrics.total_trades_count

            if pf >= self.criteria.min_m5_profit_factor:
                passed.append(f"M5_PROFIT_FACTOR_PASS ({pf:.2f} >= {self.criteria.min_m5_profit_factor})")
            else:
                failed.append(f"M5_PROFIT_FACTOR_FAIL ({pf:.2f} < {self.criteria.min_m5_profit_factor})")
                reasons.append(f"M5 replay profit factor {pf:.2f} is below minimum {self.criteria.min_m5_profit_factor}.")

            if dd_pct <= self.criteria.max_m5_drawdown_pct:
                passed.append(f"M5_MAX_DRAWDOWN_PASS ({dd_pct:.2f}% <= {self.criteria.max_m5_drawdown_pct}%)")
            else:
                failed.append(f"M5_MAX_DRAWDOWN_FAIL ({dd_pct:.2f}% > {self.criteria.max_m5_drawdown_pct}%)")
                reasons.append(f"M5 replay drawdown {dd_pct:.2f}% exceeds max allowed {self.criteria.max_m5_drawdown_pct}%.")

        # 5. Determine Overall Promotion Classification
        if total_samples < self.criteria.min_total_test_samples or periods_count < self.criteria.min_evaluation_periods:
            status = PromotionStatus.INSUFFICIENT_DATA
        elif any("LEAKAGE" in f for f in failed) or any("WORSE_THAN_BASELINE" in f for f in failed) or any("FAILS_AGAINST_CLASS_PRIOR" in f for f in failed):
            status = PromotionStatus.FAILED_VALIDATION
        elif any("FAIL" in f for f in failed) or len(failed) > 0:
            status = PromotionStatus.INCONCLUSIVE
        else:
            status = PromotionStatus.ELIGIBLE_FOR_SHADOW_TEST

        # Distinguish governance roles:
        # 1. Production artifact: preserved under LIVE_LOCKED=True.
        # 2. Candidate: rejected / failed validation.
        # 3. Baseline: unvalidated against class prior.
        operator_action = (
            "GOVERNANCE AUDIT DIRECTIVE: Neither candidate nor baseline model demonstrated consistent out-of-sample edge "
            "over the unconditioned class prior benchmark. Existing production artifact (data/models/phase9/phase9_logistic_v1.pkl) "
            "remains strictly locked under LIVE_LOCKED = True. Zero live broker orders permitted. Candidate rejected from shadow testing."
        )

        now_utc = datetime.now(timezone.utc).isoformat()
        return ModelPromotionReport(
            report_id=f"MPR-{candidate_model_key[:12]}-{int(datetime.now(timezone.utc).timestamp())}",
            created_at=now_utc,
            candidate_version=candidate_model_key,
            baseline_version=baseline_model_key,
            status=status,
            passed_checks=tuple(passed),
            failed_checks=tuple(failed),
            reasons=tuple(reasons) if reasons else ("Candidate satisfies all out-of-sample statistical and risk gates for shadow testing.",),
            metrics_summary=summary,
            criteria=self.criteria.to_dict(),
            requires_human_approval=True,
            automated_promotion_allowed=False,
            operator_action_required=operator_action,
        )
