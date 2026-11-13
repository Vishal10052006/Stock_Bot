"""Phase-19 evidence-to-candidate proposal engine."""

from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timezone
import hashlib
import json
from typing import Any, Callable, Mapping, Sequence

import pandas as pd

from experiments.definition import ExperimentDefinition
from experiments.record import ExperimentRecord
from experiments.runner import ExperimentExecution, ExperimentRunner
from learning.models import LearningExperience, LearningPattern, ErrorClass
from trading.strategy.models import BaselineStrategyConfig, StrategyConfig

from .evaluator import CandidateEvaluator
from .models import (
    ALLOWED_CHANGE_FIELDS,
    CandidateChangeField,
    CandidateComparisonReport,
    CandidateEvaluationSpec,
    CandidateExperimentBinding,
    CandidateExperimentExecution,
    CandidateImprovementProposal,
    CandidateStatus,
    CandidateValidation,
    validate_parameter_bounds,
)
from .ranking import CandidateRanker, CandidateRankingReport
from .store import CandidateImprovementStore
from .telemetry import CandidateTelemetryEmitter


class CandidateImprovementEngine:
    """Convert learning evidence into bounded research candidates.

    The engine only proposes changes to the StrategyConfig surface explicitly
    whitelisted by CandidateChangeField. It never mutates the supplied
    configuration and never promotes or enables execution.
    """

    def propose(
        self,
        experience: LearningExperience,
        *,
        baseline_strategy_fingerprint: str,
        parameter_changes: Mapping[str, object],
        experiment_definition: ExperimentDefinition,
        candidate_id: str,
        parent_version: str = "STRAT-v1.0",
        dataset_version: str = "",
        feature_version: str = "",
        model_version: str = "",
        strategy_version: str = "",
        causal_cutoff: str = "",
        source_evidence_ids: tuple[str, ...] = (),
        created_at: str | None = None,
        expected_benefit: str = "",
        failure_conditions: tuple[str, ...] | None = None,
        acceptance_criteria: tuple[str, ...] = (),
        hypothesis: str | None = None,
    ) -> CandidateImprovementProposal:
        if not isinstance(experience, LearningExperience):
            raise TypeError("experience must be a LearningExperience")
        if experience.evidence_count < 1:
            raise ValueError("experience must contain at least 1 evidence count")
        if not experience.source_trade_ids:
            raise ValueError("experience must contain non-empty source_trade_ids")
        if not isinstance(experiment_definition, ExperimentDefinition):
            raise TypeError("experiment_definition must be an ExperimentDefinition")
        if not isinstance(baseline_strategy_fingerprint, str) or not baseline_strategy_fingerprint.strip():
            raise ValueError("baseline_strategy_fingerprint must be non-empty")
        if not candidate_id.strip():
            raise ValueError("candidate_id must be non-empty")
        if not isinstance(parameter_changes, Mapping):
            raise TypeError("parameter_changes must be a mapping")
        if not parameter_changes:
            raise ValueError("parameter_changes must not be empty")

        normalized = []
        for key, value in sorted(parameter_changes.items()):
            validate_parameter_bounds(key, value)
            normalized.append((key, self._serialize_value(value)))

        allowed_by_experiment = set(experiment_definition.allowed_change)
        if not allowed_by_experiment:
            raise ValueError("experiment definition must declare allowed_change")
        undeclared = set(parameter_changes) - allowed_by_experiment
        if undeclared:
            raise ValueError(
                "candidate changes are not declared by experiment: "
                + ", ".join(sorted(undeclared))
            )
        missing_from_candidate = allowed_by_experiment - set(parameter_changes)
        if missing_from_candidate:
            raise ValueError(
                "experiment declares changes not present in candidate: "
                + ", ".join(sorted(missing_from_candidate))
            )

        expected_experiment = experiment_definition.fingerprint()
        learning_fingerprint = self._learning_fingerprint(experience)

        resolved_hypothesis = (
            hypothesis.strip()
            if (hypothesis is not None and hypothesis.strip())
            else (
                f"Test whether changing {', '.join(key for key, _ in normalized)} "
                f"reduces the observed {experience.pattern.value} condition without "
                "degrading the frozen baseline under the defined experiment."
            )
        )

        resolved_expected_benefit = (
            expected_benefit.strip()
            if expected_benefit.strip()
            else f"Reduces {experience.pattern.value} losses while maintaining baseline risk-adjusted returns."
        )

        if failure_conditions is not None and len(failure_conditions) == 0:
            raise ValueError("hypothesis must be falsifiable with at least one testable failure condition")

        resolved_failure_conditions = (
            tuple(failure_conditions)
            if failure_conditions is not None
            else (
                "Candidate OOS net PnL is inferior to frozen baseline",
                "Maximum drawdown exceeds degradation tolerance",
                "Chronological walk-forward consistency falls below threshold",
            )
        )

        resolved_acceptance_criteria = (
            tuple(acceptance_criteria)
            if acceptance_criteria
            else (
                "OOS net PnL > baseline net PnL after realistic transaction costs",
                "OOS max drawdown <= baseline max drawdown + tolerance",
                "Sample size >= minimum trades",
            )
        )

        dataset_ver = dataset_version or getattr(experiment_definition, "dataset_version", "")
        code_ver = getattr(experiment_definition, "code_version", "")

        return CandidateImprovementProposal(
            candidate_id=candidate_id.strip(),
            status=CandidateStatus.PROPOSED,
            hypothesis=resolved_hypothesis,
            rationale=experience.rationale,
            source_learning_fingerprint=learning_fingerprint,
            source_trade_ids=experience.source_trade_ids,
            baseline_strategy_fingerprint=baseline_strategy_fingerprint.strip(),
            parameter_changes=tuple(normalized),
            experiment_definition_fingerprint=expected_experiment,
            evidence_confidence=experience.confidence,
            evidence_count=experience.evidence_count,
            parent_version=parent_version,
            dataset_version=dataset_ver,
            feature_version=feature_version,
            model_version=model_version,
            strategy_version=strategy_version,
            experiment_id=experiment_definition.experiment_id,
            created_at=created_at or "",
            causal_cutoff=causal_cutoff,
            source_evidence_ids=source_evidence_ids,
            expected_benefit=resolved_expected_benefit,
            failure_conditions=resolved_failure_conditions,
            acceptance_criteria=resolved_acceptance_criteria,
        )

    def propose_candidate_from_strategy_hypothesis(
        self,
        strategy_hypothesis: Any,
        experience: LearningExperience,
        parameter_changes: Mapping[str, object],
        experiment_definition: ExperimentDefinition,
        candidate_id: str,
        baseline_strategy_fingerprint: str = "",
        parent_version: str = "STRAT-v1.0",
        dataset_version: str = "",
        feature_version: str = "",
        model_version: str = "",
        strategy_version: str = "",
        causal_cutoff: str = "",
        created_at: str | None = None,
        allow_rejected_evidence: bool = False,
    ) -> CandidateImprovementProposal:
        """Create a CandidateImprovementProposal directly bounded to a verified StrategyHypothesis (C02)."""
        # 1. Enforce hypothesis lifecycle status governance
        if hasattr(strategy_hypothesis, "status"):
            raw_status = strategy_hypothesis.status
            status_val = raw_status.value if hasattr(raw_status, "value") else str(raw_status)
            if status_val not in ("VALIDATED", "BACKTESTED"):
                raise ValueError(
                    f"strategy_hypothesis must be in VALIDATED or BACKTESTED state, got '{status_val}'"
                )

        # 2. Reject hypotheses containing unresolved or rejected/leaked evidence
        rejected = getattr(strategy_hypothesis, "rejected_evidence", ())
        if rejected and not allow_rejected_evidence:
            reasons = [r.get("reason", str(r)) for r in rejected] if isinstance(rejected[0], dict) else list(rejected)
            raise ValueError(f"cannot propose candidate from strategy_hypothesis with rejected/leaked evidence: {reasons}")

        # 3. Require measurable invalidation criteria
        inval_criteria = getattr(strategy_hypothesis, "invalidation_criteria", ())
        if not inval_criteria:
            raise ValueError("strategy_hypothesis must contain at least one measurable invalidation criterion")

        hypo_statement = getattr(strategy_hypothesis, "hypothesis_statement", str(strategy_hypothesis))
        hypo_edge = getattr(strategy_hypothesis, "expected_edge", "")
        hypo_invalidation = tuple(
            f"{c.metric} {c.operator} {c.threshold}"
            for c in inval_criteria
        )

        raw_evidence_refs = getattr(strategy_hypothesis, "evidence_references", ())
        eff_cutoff = causal_cutoff or getattr(strategy_hypothesis, "decision_timestamp", "") or ""

        # 4. Point-in-time causal cutoff validation against evidence timestamps
        if eff_cutoff and raw_evidence_refs:
            cutoff_dt = pd.to_datetime(eff_cutoff, utc=True)
            for e in raw_evidence_refs:
                avail_str = getattr(e, "available_at", None)
                if avail_str:
                    avail_dt = pd.to_datetime(avail_str, utc=True)
                    if avail_dt > cutoff_dt:
                        raise ValueError(
                            f"evidence '{getattr(e, 'evidence_id', '')}' available_at ({avail_str}) "
                            f"postdates causal_cutoff ({eff_cutoff}) (look-ahead leakage)"
                        )

        # 5. Cryptographic hypothesis & evidence identity binding
        ev_ids: list[str] = [getattr(e, "evidence_id", str(e)) for e in raw_evidence_refs]
        hypo_id = getattr(strategy_hypothesis, "hypothesis_id", "")
        hypo_fp = strategy_hypothesis.fingerprint() if hasattr(strategy_hypothesis, "fingerprint") else ""
        if hypo_id:
            ev_ids.append(f"hypothesis:{hypo_id}")
        if hypo_fp:
            ev_ids.append(f"hypo_fp:{hypo_fp}")
        ev_refs = tuple(ev_ids)

        eff_baseline_fp = baseline_strategy_fingerprint or "BASELINE_MOMENTUM_FROZEN_V1"

        return self.propose(
            experience=experience,
            baseline_strategy_fingerprint=eff_baseline_fp,
            parameter_changes=parameter_changes,
            experiment_definition=experiment_definition,
            candidate_id=candidate_id,
            parent_version=parent_version,
            dataset_version=dataset_version or getattr(strategy_hypothesis, "dataset_version", ""),
            feature_version=feature_version,
            model_version=model_version,
            strategy_version=strategy_version,
            causal_cutoff=eff_cutoff,
            source_evidence_ids=ev_refs,
            created_at=created_at,
            expected_benefit=hypo_edge,
            failure_conditions=hypo_invalidation,
            hypothesis=hypo_statement,
        )

    def propose_from_error_analysis(
        self,
        finding: Any,
        *,
        baseline_strategy: StrategyConfig,
        experiment_definition: ExperimentDefinition,
        candidate_id: str,
        parameter_changes: Mapping[str, object] | None = None,
        causal_cutoff: str = "",
        parent_version: str | None = None,
    ) -> CandidateImprovementProposal:
        """Create a candidate proposal from Phase 17 error analysis evidence."""
        pattern_type = getattr(finding, "pattern_type", None)
        pattern_val = getattr(pattern_type, "value", str(pattern_type or "UNKNOWN"))
        source_trades = tuple(getattr(finding, "source_trade_ids", ()))
        if not source_trades:
            raise ValueError("finding must contain non-empty source_trade_ids")

        finding_ts = getattr(finding, "created_at", None) or getattr(finding, "timestamp", None)
        if causal_cutoff and finding_ts and str(finding_ts) > str(causal_cutoff):
            raise ValueError("finding timestamp postdates causal_cutoff (look-ahead violation)")

        detail = getattr(finding, "detail", "Phase 17 error analysis finding")
        conditions = tuple(getattr(finding, "conditions", ()))
        ev_count = int(getattr(finding, "evidence_count", len(source_trades)))
        pop_count = int(getattr(finding, "population_count", ev_count))
        occ_rate = float(getattr(finding, "occurrence_rate", 1.0))
        avg_pnl = float(getattr(finding, "average_net_pnl", 0.0))
        tot_pnl = float(getattr(finding, "total_net_pnl", 0.0))

        # Map finding pattern type to LearningPattern enum if possible
        try:
            lp = LearningPattern(pattern_val)
        except Exception:
            lp = LearningPattern.LOSS

        experience = LearningExperience(
            pattern=lp,
            error_class=ErrorClass.CONTEXT_LOSS_CLUSTER,
            evidence_count=ev_count,
            population_count=pop_count,
            occurrence_rate=occ_rate,
            confidence=round(min(1.0, max(0.1, occ_rate)), 4),
            average_reward=avg_pnl,
            total_reward=tot_pnl,
            source_trade_ids=source_trades,
            rationale=f"Phase 17 error finding {pattern_val}: {detail}",
            conditions=conditions,
            average_net_pnl=avg_pnl,
            total_net_pnl=tot_pnl,
            detail=detail,
        )

        changes = parameter_changes
        if changes is None:
            # Deterministic parameter adaptation based on observed failure pattern
            allowed = set(experiment_definition.allowed_change)
            if "baseline.minimum_rvol" in allowed:
                changes = {"baseline.minimum_rvol": round(baseline_strategy.baseline.minimum_rvol + 0.15, 2)}
            elif "baseline.minimum_regime_probability" in allowed:
                changes = {"baseline.minimum_regime_probability": round(min(0.95, baseline_strategy.baseline.minimum_regime_probability + 0.10), 2)}
            elif "prediction_min_probability" in allowed:
                changes = {"prediction_min_probability": round(min(0.95, baseline_strategy.prediction_min_probability + 0.05), 2)}
            elif "max_cost_fraction" in allowed:
                changes = {"max_cost_fraction": round(max(0.0001, baseline_strategy.max_cost_fraction * 0.8), 5)}
            else:
                raise ValueError("cannot deduce candidate parameter changes from experiment definition")

        baseline_fp = self.strategy_config_fingerprint(baseline_strategy)
        parent_ver = parent_version or baseline_strategy.strategy_version

        return self.propose(
            experience,
            baseline_strategy_fingerprint=baseline_fp,
            parameter_changes=changes,
            experiment_definition=experiment_definition,
            candidate_id=candidate_id,
            parent_version=parent_ver,
            causal_cutoff=causal_cutoff,
            strategy_version=baseline_strategy.strategy_version,
            source_evidence_ids=(f"finding_{pattern_val}",),
        )

    def propose_from_learning_evidence(
        self,
        evidence: Any,
        *,
        baseline_strategy: StrategyConfig,
        experiment_definition: ExperimentDefinition,
        candidate_id: str,
        parameter_changes: Mapping[str, object],
        causal_cutoff: str = "",
        parent_version: str | None = None,
    ) -> CandidateImprovementProposal:
        """Create a candidate proposal from Phase 18 learning evidence."""
        pattern = str(getattr(evidence, "pattern", "UNKNOWN"))
        source_trades = tuple(getattr(evidence, "source_trade_ids", ()))
        if not source_trades:
            raise ValueError("evidence must contain non-empty source_trade_ids")
        ev_count = int(getattr(evidence, "evidence_count", len(source_trades) or 0))
        if ev_count < 1:
            raise ValueError("evidence must contain at least 1 evidence count")

        ev_ts = getattr(evidence, "created_at", None) or getattr(evidence, "timestamp", None)
        if causal_cutoff and ev_ts and str(ev_ts) > str(causal_cutoff):
            raise ValueError("evidence timestamp postdates causal_cutoff (look-ahead violation)")

        ev_id = str(getattr(evidence, "evidence_id", "EV-UNKNOWN"))
        confidence = float(getattr(evidence, "confidence", 0.5))
        rationale = str(getattr(evidence, "rationale", "Phase 18 learning evidence"))

        try:
            lp = LearningPattern(pattern)
        except Exception:
            lp = LearningPattern.LOSS

        pop_count = max(ev_count, int(getattr(evidence, "population_count", ev_count)))
        experience = LearningExperience(
            pattern=lp,
            error_class=ErrorClass.CONTEXT_LOSS_CLUSTER,
            evidence_count=ev_count,
            population_count=pop_count,
            confidence=confidence,
            source_trade_ids=source_trades,
            rationale=rationale,
        )

        baseline_fp = self.strategy_config_fingerprint(baseline_strategy)
        parent_ver = parent_version or baseline_strategy.strategy_version

        return self.propose(
            experience,
            baseline_strategy_fingerprint=baseline_fp,
            parameter_changes=parameter_changes,
            experiment_definition=experiment_definition,
            candidate_id=candidate_id,
            parent_version=parent_ver,
            causal_cutoff=causal_cutoff,
            strategy_version=baseline_strategy.strategy_version,
            source_evidence_ids=(ev_id,),
        )

    def evaluate_proposal(
        self,
        candidate: CandidateImprovementProposal,
        baseline_config: StrategyConfig,
        dataset: pd.DataFrame,
        *,
        feature_columns: tuple[str, ...] = (),
        evaluator: CandidateEvaluator | None = None,
        store: CandidateImprovementStore | None = None,
        custom_backtest_fn: Callable[[StrategyConfig, pd.DataFrame], Sequence[Mapping[str, Any]]] | None = None,
    ) -> tuple[CandidateImprovementProposal, CandidateComparisonReport]:
        """Perform comparative evaluation between candidate and baseline.

        Updates candidate status to ELIGIBLE_FOR_REVIEW, REJECTED, or BLOCKED.
        Never promotes or mutates the production strategy.
        """
        if candidate.status is not CandidateStatus.PROPOSED:
            raise ValueError(f"candidate must be in PROPOSED state to evaluate (got {candidate.status.value})")

        actual_baseline_fp = self.strategy_config_fingerprint(baseline_config)
        if candidate.baseline_strategy_fingerprint != actual_baseline_fp:
            raise ValueError("candidate baseline fingerprint does not match provided baseline_config")

        research_config = self.materialize_strategy_config(candidate, baseline_config)
        ev = evaluator or CandidateEvaluator()

        report = ev.evaluate(
            candidate,
            baseline_config,
            research_config,
            dataset,
            feature_columns=feature_columns,
            custom_backtest_fn=custom_backtest_fn,
        )

        updated_candidate = candidate.with_status(
            report.decision,
            rejection_reasons=report.rejection_reasons,
            validation_fingerprints=(report.fingerprint,),
        )

        if store is not None:
            store.save_proposal(candidate)
            store.save_evaluation(report)
            store.update_proposal_status(
                candidate.candidate_id,
                report.decision,
                rejection_reasons=report.rejection_reasons,
                validation_fingerprints=(report.fingerprint,),
            )

        return updated_candidate, report

    @staticmethod
    def bind_to_experiment(
        candidate: CandidateImprovementProposal,
        experiment_definition: ExperimentDefinition,
    ) -> CandidateExperimentBinding:
        """Bind a candidate only to the exact frozen definition it declares."""
        if not isinstance(candidate, CandidateImprovementProposal):
            raise TypeError("candidate must be a CandidateImprovementProposal")
        if not isinstance(experiment_definition, ExperimentDefinition):
            raise TypeError("experiment_definition must be an ExperimentDefinition")
        if candidate.status is not CandidateStatus.PROPOSED:
            raise ValueError("candidate must remain PROPOSED before experiment binding")

        definition_fingerprint = experiment_definition.fingerprint()
        if candidate.experiment_definition_fingerprint != definition_fingerprint:
            raise ValueError("candidate experiment definition fingerprint mismatch")

        candidate_fields = {key for key, _ in candidate.parameter_changes}
        experiment_fields = set(experiment_definition.allowed_change)
        if candidate_fields != experiment_fields:
            raise ValueError("candidate parameter changes do not exactly match experiment allowed_change")

        return CandidateExperimentBinding(
            candidate_fingerprint=candidate.fingerprint,
            experiment_definition_fingerprint=definition_fingerprint,
            baseline_strategy_fingerprint=candidate.baseline_strategy_fingerprint,
            parameter_changes=candidate.parameter_changes,
        )

    @staticmethod
    def materialize_strategy_config(
        candidate: CandidateImprovementProposal,
        baseline_config: StrategyConfig,
        *,
        expected_baseline_fingerprint: str | None = None,
    ) -> StrategyConfig:
        """Create an immutable research-only StrategyConfig from a candidate.

        This is a pure constructor boundary. It never changes the supplied
        baseline object and never returns Risk/Execution configuration.
        """
        if not isinstance(candidate, CandidateImprovementProposal):
            raise TypeError("candidate must be a CandidateImprovementProposal")
        if not isinstance(baseline_config, StrategyConfig):
            raise TypeError("baseline_config must be a StrategyConfig")
        if candidate.status is not CandidateStatus.PROPOSED:
            raise ValueError("candidate must be PROPOSED before materialization")

        actual_fingerprint = CandidateImprovementEngine.strategy_config_fingerprint(
            baseline_config
        )
        if (
            expected_baseline_fingerprint is not None
            and actual_fingerprint != expected_baseline_fingerprint
        ):
            raise ValueError("baseline strategy fingerprint mismatch")
        if candidate.baseline_strategy_fingerprint != actual_fingerprint:
            raise ValueError("candidate is bound to a different baseline strategy")

        config = baseline_config
        for key, serialized_value in candidate.parameter_changes:
            value = json.loads(serialized_value)
            if key == "baseline.minimum_rvol":
                config = replace(
                    config,
                    baseline=replace(config.baseline, minimum_rvol=float(value)),
                )
            elif key == "baseline.minimum_regime_probability":
                config = replace(
                    config,
                    baseline=replace(
                        config.baseline,
                        minimum_regime_probability=float(value),
                    ),
                )
            elif key == "prediction_min_probability":
                config = replace(config, prediction_min_probability=float(value))
            elif key == "prediction_min_margin":
                config = replace(config, prediction_min_margin=float(value))
            elif key == "prediction_max_age_seconds":
                config = replace(config, prediction_max_age_seconds=int(value))
            elif key == "expected_value_threshold":
                config = replace(config, expected_value_threshold=float(value))
            elif key == "max_cost_fraction":
                config = replace(config, max_cost_fraction=float(value))
            elif key == "allowed_regimes":
                if not isinstance(value, (list, tuple)) or not value:
                    raise ValueError("allowed_regimes candidate value must be a non-empty sequence")
                config = replace(config, allowed_regimes=tuple(str(item) for item in value))
            elif key == "require_prediction_direction_alignment":
                config = replace(
                    config,
                    require_prediction_direction_alignment=bool(value),
                )
            elif key == "require_analysis_alignment":
                config = replace(config, require_analysis_alignment=bool(value))
            elif key == "require_liquidity_when_present":
                config = replace(config, require_liquidity_when_present=bool(value))
            else:
                raise ValueError(f"unsupported candidate change field: {key}")

        return config

    @staticmethod
    def strategy_config_fingerprint(config: StrategyConfig) -> str:
        """Return deterministic identity for a StrategyConfig research baseline."""
        if not isinstance(config, StrategyConfig):
            raise TypeError("config must be a StrategyConfig")
        payload = {
            "strategy_id": config.strategy_id,
            "strategy_version": config.strategy_version,
            "baseline": {
                "minimum_rvol": config.baseline.minimum_rvol,
                "minimum_regime_probability": config.baseline.minimum_regime_probability,
                "strategy_version": config.baseline.strategy_version,
            },
            "prediction_min_probability": config.prediction_min_probability,
            "prediction_min_margin": config.prediction_min_margin,
            "prediction_max_age_seconds": config.prediction_max_age_seconds,
            "expected_value_threshold": config.expected_value_threshold,
            "max_cost_fraction": config.max_cost_fraction,
            "allowed_regimes": list(config.allowed_regimes),
            "require_prediction_direction_alignment": config.require_prediction_direction_alignment,
            "require_analysis_alignment": config.require_analysis_alignment,
            "require_liquidity_when_present": config.require_liquidity_when_present,
            "cost_model_version": config.cost_model_version,
            "candidate_policy_version": config.candidate_policy_version,
        }
        return hashlib.sha256(
            json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()

    @classmethod
    def execute_bound_experiment(
        cls,
        candidate: CandidateImprovementProposal,
        experiment_definition: ExperimentDefinition,
        baseline_config: StrategyConfig,
        executor: Callable[[ExperimentDefinition, StrategyConfig], ExperimentRecord],
    ) -> CandidateExperimentExecution:
        """Execute a candidate using its materialized research strategy config.

        The baseline is fingerprint-checked, the candidate is materialized into
        a new immutable StrategyConfig, and only that research config is passed
        to the executor. The authoritative baseline is never mutated. The
        executor cannot receive Risk or Execution configuration through this
        boundary.
        """
        binding = cls.bind_to_experiment(candidate, experiment_definition)
        research_config = cls.materialize_strategy_config(
            candidate,
            baseline_config,
            expected_baseline_fingerprint=binding.baseline_strategy_fingerprint,
        )

        def bound_executor(definition: ExperimentDefinition) -> ExperimentRecord:
            return executor(definition, research_config)

        execution: ExperimentExecution = ExperimentRunner(experiment_definition).run(
            bound_executor
        )
        return CandidateExperimentExecution(binding=binding, execution=execution)

    @staticmethod
    def validate(
        candidate: CandidateImprovementProposal,
        *,
        minimum_evidence: int = 3,
        minimum_confidence: float = 0.0,
    ) -> CandidateValidation:
        if not isinstance(candidate, CandidateImprovementProposal):
            raise TypeError("candidate must be a CandidateImprovementProposal")
        reasons: list[str] = []
        if candidate.status is not CandidateStatus.PROPOSED:
            reasons.append("candidate must be PROPOSED")
        if candidate.evidence_count < minimum_evidence:
            reasons.append("insufficient evidence")
        if candidate.evidence_confidence < minimum_confidence:
            reasons.append("insufficient evidence confidence")
        for key, _ in candidate.parameter_changes:
            if key not in ALLOWED_CHANGE_FIELDS:
                reasons.append(f"forbidden candidate change field: {key}")
        return CandidateValidation(
            accepted=not reasons,
            candidate_fingerprint=candidate.fingerprint,
            reasons=tuple(reasons),
        )

    @staticmethod
    def _serialize_value(value: object) -> str:
        try:
            return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)
        except (TypeError, ValueError) as exc:
            raise ValueError("candidate parameter value must be serializable") from exc

    @staticmethod
    def _learning_fingerprint(experience: LearningExperience) -> str:
        payload = {
            "pattern": experience.pattern.value,
            "error_class": experience.error_class.value,
            "source_trade_ids": list(experience.source_trade_ids),
            "conditions": list(experience.conditions),
            "evidence_count": experience.evidence_count,
            "population_count": experience.population_count,
            "occurrence_rate": experience.occurrence_rate,
            "confidence": experience.confidence,
            "average_net_pnl": experience.average_net_pnl,
            "total_net_pnl": experience.total_net_pnl,
            "rationale": experience.rationale,
            "detail": experience.detail,
        }
        return hashlib.sha256(
            json.dumps(payload, sort_keys=True, separators=(",", ":")).encode("utf-8")
        ).hexdigest()


    @staticmethod
    def rank_candidates(
        reports: Sequence[CandidateComparisonReport],
        *,
        baseline_report: CandidateComparisonReport | None = None,
        created_at: str = "",
    ) -> CandidateRankingReport:
        """Rank multiple evaluated candidates against the authoritative frozen baseline."""
        ranker = CandidateRanker()
        return ranker.rank(reports, baseline_report=baseline_report, created_at=created_at)

    @staticmethod
    def emit_monitoring_telemetry(
        report: CandidateComparisonReport,
        *,
        pipeline: Any | None = None,
    ) -> Any:
        """Emit candidate validation metrics to operational monitoring telemetry."""
        return CandidateTelemetryEmitter.emit_monitoring_telemetry(report, pipeline=pipeline)

    @staticmethod
    def emit_learning_feedback(
        candidate: CandidateImprovementProposal,
        report: CandidateComparisonReport,
        *,
        learning_store: Any | None = None,
    ) -> Any:
        """Emit failed candidate evidence back into the self-learning engine."""
        return CandidateTelemetryEmitter.emit_learning_feedback(
            candidate, report, learning_store=learning_store
        )


__all__ = ["CandidateImprovementEngine"]
