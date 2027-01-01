"""Phase 19 telemetry bridge to operational monitoring (M-series) and self-learning (SL-series).

Feeds:
- Candidate validation metrics into StrategyMonitoringSnapshot (M-01 through M-24).
- Failed / rejected candidate evidence back into LearningExperience (SL-00 through SL-26).
- Audit trail fingerprints for experiment lineage verification.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Mapping

from learning.models import ErrorClass, LearningExperience, LearningPattern
from monitoring.strategy import StrategyMonitoringSnapshot

from .models import CandidateComparisonReport, CandidateImprovementProposal, CandidateStatus


class CandidateTelemetryEmitter:
    """Emits auditable telemetry to monitoring and feeds failed candidate evidence to self-learning."""

    @staticmethod
    def emit_monitoring_telemetry(
        report: CandidateComparisonReport,
        *,
        pipeline: Any | None = None,
    ) -> StrategyMonitoringSnapshot:
        """Translate candidate comparison report into an operational StrategyMonitoringSnapshot."""
        if not isinstance(report, CandidateComparisonReport):
            raise TypeError("report must be a CandidateComparisonReport")

        m = report.candidate_metrics
        trade_count = m.trade_count
        wins = int(round(m.win_rate * trade_count)) if trade_count > 0 else 0
        losses = trade_count - wins

        snapshot = StrategyMonitoringSnapshot(
            decisions=max(trade_count, 1),
            trades=trade_count,
            long_trades=trade_count,  # standard candidate backtest simulation
            short_trades=0,
            no_trade=0,
            wins=wins,
            losses=losses,
            net_pnl=float(m.net_pnl),
        )

        if pipeline is not None and hasattr(pipeline, "record_metric"):
            pipeline.record_metric(
                f"candidate.{report.candidate_id}.net_pnl",
                float(m.net_pnl),
            )
            pipeline.record_metric(
                f"candidate.{report.candidate_id}.max_drawdown",
                float(m.max_drawdown),
            )
            pipeline.record_metric(
                f"candidate.{report.candidate_id}.win_rate",
                float(m.win_rate),
            )
            if report.decision is CandidateStatus.BLOCKED and hasattr(pipeline, "_alert"):
                pipeline._alert(
                    code="CANDIDATE_VALIDATION_BLOCKED",
                    component="CandidateImprovementEngine",
                    message=f"Candidate {report.candidate_id} blocked: {', '.join(report.rejection_reasons)}",
                )

        return snapshot

    @staticmethod
    def emit_learning_feedback(
        candidate: CandidateImprovementProposal,
        report: CandidateComparisonReport,
        *,
        learning_store: Any | None = None,
    ) -> LearningExperience | None:
        """Convert a rejected or blocked candidate into a LearningExperience for future learning cycles."""
        if not isinstance(candidate, CandidateImprovementProposal):
            raise TypeError("candidate must be a CandidateImprovementProposal")
        if not isinstance(report, CandidateComparisonReport):
            raise TypeError("report must be a CandidateComparisonReport")

        # Only emit learning evidence for failed/blocked candidates
        if report.decision not in (CandidateStatus.REJECTED, CandidateStatus.BLOCKED):
            return None

        primary_failure = report.rejection_reasons[0] if report.rejection_reasons else "UNKNOWN_REJECTION"

        # Determine appropriate failure pattern
        if "DRAWDOWN" in primary_failure:
            pattern = LearningPattern.COST_DRAG
        elif "LEAKAGE" in primary_failure or "CAUSAL" in primary_failure:
            pattern = LearningPattern.LOSS
        elif "SAMPLE_SIZE" in primary_failure:
            pattern = LearningPattern.LOW_RVOL_SIDEWAYS_BREAKOUT
        else:
            pattern = LearningPattern.LOSS

        changes_summary = ", ".join(f"{k}={v}" for k, v in candidate.parameter_changes)
        detail = (
            f"Candidate {candidate.candidate_id} with mutations [{changes_summary}] "
            f"failed validation ({report.decision.value}): {'; '.join(report.rejection_reasons)}"
        )

        experience = LearningExperience(
            pattern=pattern,
            error_class=ErrorClass.CONTEXT_LOSS_CLUSTER,
            evidence_count=candidate.evidence_count,
            population_count=max(candidate.evidence_count, report.candidate_metrics.trade_count),
            occurrence_rate=1.0 - report.candidate_metrics.win_rate if report.candidate_metrics.trade_count else 1.0,
            confidence=0.90,
            average_reward=report.candidate_metrics.expectancy,
            total_reward=report.candidate_metrics.net_pnl,
            source_trade_ids=candidate.source_trade_ids,
            rationale=f"Failed candidate feedback: {primary_failure}",
            conditions=tuple(report.rejection_reasons),
            average_net_pnl=report.candidate_metrics.expectancy,
            total_net_pnl=report.candidate_metrics.net_pnl,
            detail=detail,
        )

        if learning_store is not None and hasattr(learning_store, "save_experience"):
            learning_store.save_experience(experience)

        return experience


__all__ = ["CandidateTelemetryEmitter"]
