"""Autonomous Research-Task Generation Engine (Phase 3).

Connects completed Phase 2 trade outcome diagnostics (TradeDiagnosisResult) and empirical
error findings (ErrorAnalysisReport) to targeted autonomous research queries.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Mapping, Sequence
import uuid

from analysis.outcome_diagnostics import DiagnosticClassification, TradeDiagnosisResult
from research.discovery.contracts import (
    AutonomousResearchTask,
    ResearchSourceType,
    ResearchTaskStatus,
    ResearchTaskTrigger,
)


class AutonomousResearchTaskGenerator:
    """Generates structured autonomous research tasks from empirical trade defects and knowledge gaps."""

    @classmethod
    def generate_from_trade_diagnosis(
        cls,
        diagnosis: TradeDiagnosisResult,
        *,
        created_at: datetime | None = None,
    ) -> AutonomousResearchTask:
        """Create a targeted research task from a completed trade diagnosis."""
        now = created_at or datetime.now(timezone.utc)
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)

        sym = diagnosis.symbol
        classif = diagnosis.classification

        # Map diagnostic classification to specific search queries, target channels, and triggers
        if classif == DiagnosticClassification.REGIME_MISMATCH:
            trigger = ResearchTaskTrigger.REGIME_MISMATCH
            query = f"{sym} intraday breakout failure market regime detection ADX volatility"
            target_sources = (
                ResearchSourceType.ARXIV,
                ResearchSourceType.WEB_SEARCH,
                ResearchSourceType.REGULATORY,
            )
            rationale = (
                f"Trade {diagnosis.trade_id} on {sym} failed due to regime mismatch. "
                f"Researching dynamic regime classification and filtering to prevent premature breakout authorization."
            )
        elif classif == DiagnosticClassification.PREDICTION_CALIBRATION_ERROR:
            trigger = ResearchTaskTrigger.CALIBRATION_ERROR
            query = f"financial machine learning probability calibration Brier score temperature scaling {sym}"
            target_sources = (
                ResearchSourceType.ARXIV,
                ResearchSourceType.WEB_SEARCH,
            )
            rationale = (
                f"Trade {diagnosis.trade_id} failed with high prediction confidence ({diagnosis.confidence_score*100:.1f}%). "
                f"Researching calibration techniques to align confidence scores with empirical base rates."
            )
        elif classif == DiagnosticClassification.EXECUTION_COST_DRAG:
            trigger = ResearchTaskTrigger.COST_DRAG
            query = f"intraday execution slippage transaction cost hurdle NSE equity {sym}"
            target_sources = (
                ResearchSourceType.ARXIV,
                ResearchSourceType.REGULATORY,
                ResearchSourceType.WEB_SEARCH,
            )
            rationale = (
                f"Trade {diagnosis.trade_id} on {sym} suffered net loss due to cost drag (fees/slippage). "
                f"Researching optimal target distance and liquidity friction hurdles on NSE."
            )
        elif classif == DiagnosticClassification.NEWS_DRIVEN_ADVERSE_MOVE:
            trigger = ResearchTaskTrigger.NEWS_SHOCK
            query = f"{sym} corporate disclosures SEBI surveillance news announcement"
            target_sources = (
                ResearchSourceType.REGULATORY,
                ResearchSourceType.FINANCIAL_NEWS,
                ResearchSourceType.YOUTUBE,
            )
            rationale = (
                f"Trade {diagnosis.trade_id} on {sym} coincided with active news/sentiment risk. "
                f"Investigating corporate disclosures and regulatory circulars affecting {sym} price volatility."
            )
        elif classif in (DiagnosticClassification.POOR_ENTRY_TIMING, DiagnosticClassification.TREND_REVERSAL):
            trigger = ResearchTaskTrigger.TRADING_ERROR
            query = f"intraday momentum exhaustion pullback confirmation trailing stop {sym}"
            target_sources = (
                ResearchSourceType.ARXIV,
                ResearchSourceType.WEB_SEARCH,
                ResearchSourceType.YOUTUBE,
            )
            rationale = (
                f"Trade {diagnosis.trade_id} suffered entry timing or trend reversal issue. "
                f"Researching multi-bar confirmation filters and dynamic trailing stop algorithms."
            )
        else:
            trigger = ResearchTaskTrigger.KNOWLEDGE_GAP
            query = f"{sym} quantitative trading setup statistical edge NSE"
            target_sources = (
                ResearchSourceType.WEB_SEARCH,
                ResearchSourceType.REGULATORY,
            )
            rationale = f"General empirical research on {sym} trading performance and market structure."

        task_id = f"TASK-RES-{uuid.uuid4().hex[:10]}"

        return AutonomousResearchTask(
            task_id=task_id,
            trigger_type=trigger,
            topic=f"Outcome Diagnosis Resolution: {classif.value} on {sym}",
            query=query,
            symbols=(sym,),
            target_source_types=target_sources,
            rationale=rationale,
            status=ResearchTaskStatus.PENDING,
            created_at=now,
            metadata={
                "source_trade_id": diagnosis.trade_id,
                "diagnostic_classification": classif.value,
                "is_defect": diagnosis.is_defect,
                "confidence_score": diagnosis.confidence_score,
                "net_pnl": diagnosis.net_pnl,
            },
        )

    @classmethod
    def generate_for_knowledge_gap(
        cls,
        topic: str,
        symbols: Sequence[str] = (),
        *,
        query: str | None = None,
        rationale: str = "Knowledge gap investigation",
        created_at: datetime | None = None,
    ) -> AutonomousResearchTask:
        """Create a general knowledge gap research task."""
        now = created_at or datetime.now(timezone.utc)
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)

        clean_topic = topic.strip()
        search_query = query.strip() if query else f"{clean_topic} quantitative trading research"
        symbol_tuple = tuple(sorted(set(s.strip().upper() for s in symbols if s.strip())))

        task_id = f"TASK-GAP-{uuid.uuid4().hex[:10]}"

        return AutonomousResearchTask(
            task_id=task_id,
            trigger_type=ResearchTaskTrigger.KNOWLEDGE_GAP,
            topic=clean_topic,
            query=search_query,
            symbols=symbol_tuple,
            target_source_types=(
                ResearchSourceType.WEB_SEARCH,
                ResearchSourceType.ARXIV,
                ResearchSourceType.REGULATORY,
            ),
            rationale=rationale,
            status=ResearchTaskStatus.PENDING,
            created_at=now,
        )


__all__ = ["AutonomousResearchTaskGenerator"]
