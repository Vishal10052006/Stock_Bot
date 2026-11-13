"""Autonomous Strategy Hypothesis Generator & Orchestrator (Phase 4.2 Modules C–G, I).

Autonomously transforms qualified Phase 4.1 StrategyOpportunity records into
falsifiable, evidence-grounded StrategyHypothesis instances with:
- Whitelisted, structured RuleCondition entry and exit conditions (zero executable Python code).
- Rigorous, measurable FalsificationCriterion specifications (14.0 bps friction, profit factor, win rate).
- Point-in-time causal verification (available_at <= decision_timestamp).
- Causal market regime integration (linking TradeDecisionRecord or verified diagnostics).
- Immutable versioning, SHA-256 fingerprinting, and idempotent persistence.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
import math
from pathlib import Path
from typing import Any, Mapping, Sequence

from journal.models import TradeDecisionRecord
from .builder import StrategyHypothesisBuilder
from .models import (
    EvidenceReference,
    FalsificationCriterion,
    HypothesisRevision,
    HypothesisStatus,
    RuleCondition,
    StrategyHypothesis,
    UNFALSIFIABLE_PATTERNS,
)
from .opportunity import OpportunityStatus, StrategyOpportunity, StrategyOpportunityStore
from .qualification import OpportunityQualificationResult, OpportunityQualifier, QualificationStatus
from .regime_resolver import CausalRegimeResolver, RegimeResolutionStatus, ResolvedRegimeContext
from .store import HypothesisStore
from .validator import HypothesisValidator


class GenerationOutcome(str, Enum):
    """Auditable classification of hypothesis generation attempts."""

    GENERATION_SUCCESS = "GENERATION_SUCCESS"
    OPPORTUNITY_NOT_QUALIFIED = "OPPORTUNITY_NOT_QUALIFIED"
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"
    UNKNOWN_MARKET_REGIME = "UNKNOWN_MARKET_REGIME"
    INVALID_RULE_CONDITION = "INVALID_RULE_CONDITION"
    UNSUPPORTED_INDICATOR = "UNSUPPORTED_INDICATOR"
    MISSING_FALSIFICATION_CRITERION = "MISSING_FALSIFICATION_CRITERION"
    FUTURE_EVIDENCE_REJECTED = "FUTURE_EVIDENCE_REJECTED"
    PROVENANCE_MISMATCH = "PROVENANCE_MISMATCH"
    HYPOTHESIS_VALIDATION_FAILED = "HYPOTHESIS_VALIDATION_FAILED"
    DUPLICATE_HYPOTHESIS = "DUPLICATE_HYPOTHESIS"
    PERSISTENCE_FAILURE = "PERSISTENCE_FAILURE"


APPROVED_INDICATORS: frozenset[str] = frozenset({
    "ADX",
    "ADX_14",
    "RSI",
    "RSI_14",
    "ATR",
    "ATR_14",
    "EMA_9",
    "EMA_21",
    "EMA_50",
    "EMA_200",
    "SMA_20",
    "SMA_50",
    "VWAP",
    "MACD",
    "MACD_SIGNAL",
    "MACD_HIST",
    "RVOL",
    "RVOL_20",
    "SUPERTREND",
    "BB_UPPER",
    "BB_LOWER",
    "BB_WIDTH",
    "VOLUME",
    "VOLUME_SMA_20",
    "CLOSE",
    "OPEN",
    "HIGH",
    "LOW",
    "EMA_ALIGNMENT",
})

APPROVED_OPERATORS: frozenset[str] = frozenset({
    ">",
    "<",
    ">=",
    "<=",
    "==",
    "!=",
    "CROSSES_ABOVE",
    "CROSSES_BELOW",
})

APPROVED_FALSIFICATION_OPERATORS: frozenset[str] = frozenset({
    ">",
    "<",
    ">=",
    "<=",
    "==",
})


class RuleConditionBuilder:
    """Constructs and validates whitelisted, non-executable RuleCondition instances."""

    @classmethod
    def validate_condition(cls, condition: RuleCondition) -> None:
        """Validate an individual RuleCondition against whitelist and bounds."""
        norm_indicator = condition.indicator.strip().upper()
        if norm_indicator not in APPROVED_INDICATORS:
            raise ValueError(f"UNSUPPORTED_INDICATOR: '{condition.indicator}' is not in approved registry")

        if condition.operator not in APPROVED_OPERATORS:
            raise ValueError(f"PROHIBITED_OPERATOR: '{condition.operator}' is not an approved rule operator")

        # Threshold validation: float or recognized string indicator
        if isinstance(condition.threshold, (int, float)):
            val = float(condition.threshold)
            if not math.isfinite(val):
                raise ValueError("INVALID_THRESHOLD: numeric threshold must be finite (not NaN or Inf)")
        elif isinstance(condition.threshold, str):
            clean_str = condition.threshold.strip().upper()
            if not clean_str or (clean_str not in APPROVED_INDICATORS and not clean_str.replace(".", "", 1).isdigit()):
                raise ValueError(f"INVALID_THRESHOLD: string threshold '{condition.threshold}' must be an approved indicator or numeric")
        else:
            raise ValueError(f"INVALID_THRESHOLD_TYPE: unsupported threshold type {type(condition.threshold).__name__}")

    @classmethod
    def build_conditions_for_category(
        cls,
        category: str,
        regime: str = "UNKNOWN",
    ) -> tuple[tuple[RuleCondition, ...], tuple[RuleCondition, ...]]:
        """Synthesize evidence-grounded entry and exit rule conditions for a diagnostic category."""
        cat_clean = category.strip().upper()

        if cat_clean == "REGIME_MISMATCH":
            # Filter choppy regimes: require strong ADX trend confirmation
            entry = (
                RuleCondition(indicator="ADX", operator=">", threshold=25.0),
                RuleCondition(indicator="CLOSE", operator=">", threshold="VWAP"),
            )
            exit_conds = (
                RuleCondition(indicator="CLOSE", operator="<", threshold="EMA_21"),
                RuleCondition(indicator="RSI", operator="<", threshold=40.0),
            )
        elif cat_clean == "FALSE_BREAKOUT":
            # Volume expansion required to confirm breakout
            entry = (
                RuleCondition(indicator="RVOL", operator=">", threshold=1.5),
                RuleCondition(indicator="CLOSE", operator=">", threshold="VWAP"),
            )
            exit_conds = (
                RuleCondition(indicator="CLOSE", operator="<", threshold="VWAP"),
                RuleCondition(indicator="RSI", operator="<", threshold=45.0),
            )
        elif cat_clean == "VOLATILITY_ESTIMATION_ERROR":
            # Avoid trading in suppressed volatility or wide noise bars
            entry = (
                RuleCondition(indicator="ATR", operator=">", threshold=0.50),
                RuleCondition(indicator="BB_WIDTH", operator=">", threshold=0.02),
            )
            exit_conds = (
                RuleCondition(indicator="ATR", operator=">", threshold=2.50),
            )
        elif cat_clean == "POOR_ENTRY_TIMING":
            # Require pullback confirmation before order fill
            entry = (
                RuleCondition(indicator="RSI", operator=">", threshold=50.0),
                RuleCondition(indicator="RVOL", operator=">", threshold=1.2),
            )
            exit_conds = (
                RuleCondition(indicator="CLOSE", operator="<", threshold="EMA_9"),
            )
        elif cat_clean == "SUBOPTIMAL_STOP_PLACEMENT":
            entry = (
                RuleCondition(indicator="ATR", operator=">", threshold=0.50),
            )
            exit_conds = (
                RuleCondition(indicator="ATR", operator=">", threshold=2.0),
            )
        elif cat_clean == "EXECUTION_COST_DRAG":
            # Require larger momentum expansion to overcome transaction friction
            entry = (
                RuleCondition(indicator="RVOL", operator=">", threshold=2.0),
                RuleCondition(indicator="ADX", operator=">", threshold=30.0),
            )
            exit_conds = (
                RuleCondition(indicator="RSI", operator=">", threshold=75.0),
            )
        elif cat_clean in {"REPEATABLE_WIN_CLEAN_TREND", "REPEATABLE_WIN_MOMENTUM"}:
            entry = (
                RuleCondition(indicator="ADX", operator=">", threshold=25.0),
                RuleCondition(indicator="CLOSE", operator=">", threshold="EMA_9"),
            )
            exit_conds = (
                RuleCondition(indicator="CLOSE", operator="<", threshold="EMA_21"),
            )
        else:
            # Baseline conservative trend filter
            entry = (
                RuleCondition(indicator="ADX", operator=">", threshold=20.0),
                RuleCondition(indicator="CLOSE", operator=">", threshold="VWAP"),
            )
            exit_conds = (
                RuleCondition(indicator="CLOSE", operator="<", threshold="VWAP"),
            )

        # Validate all generated conditions
        for cond in entry:
            cls.validate_condition(cond)
        for cond in exit_conds:
            cls.validate_condition(cond)

        return entry, exit_conds


class FalsificationCriterionBuilder:
    """Constructs measurable, unambiguous disprovability criteria for strategy hypotheses."""

    @classmethod
    def build_criteria_for_category(
        cls,
        category: str,
        friction_bps: float = 14.0,
    ) -> tuple[FalsificationCriterion, ...]:
        """Generate baseline non-negotiable and category-specific falsification criteria."""
        criteria: list[FalsificationCriterion] = [
            FalsificationCriterion(
                metric="min_win_rate",
                operator="<",
                threshold=0.50,
                rationale="Reject if Out-of-Sample win rate falls below 50.0% under transaction friction.",
            ),
            FalsificationCriterion(
                metric="min_profit_factor",
                operator="<",
                threshold=1.05,
                rationale="Reject if gross wins do not cover gross losses with at least 1.05 profit factor.",
            ),
            FalsificationCriterion(
                metric="net_pnl",
                operator="<=",
                threshold=0.0,
                rationale=f"Reject if strategy cannot achieve positive net PnL under retail {friction_bps:.1f} bps round-trip friction.",
            ),
            FalsificationCriterion(
                metric="max_drawdown",
                operator=">",
                threshold=5000.0,
                rationale="Reject if historical drawdown exceeds risk ceiling of ₹5,000.00.",
            ),
        ]

        cat_clean = category.strip().upper()
        if cat_clean == "FALSE_BREAKOUT":
            criteria.append(
                FalsificationCriterion(
                    metric="false_breakout_rate",
                    operator=">",
                    threshold=0.35,
                    rationale="Reject if proposed volume filter fails to reduce false breakout rate below 35.0%.",
                )
            )
        elif cat_clean == "REGIME_MISMATCH":
            criteria.append(
                FalsificationCriterion(
                    metric="regime_loss_rate",
                    operator=">",
                    threshold=0.30,
                    rationale="Reject if setup suffers > 30.0% losses during sideways or unconfirmed trend regimes.",
                )
            )
        elif cat_clean == "EXECUTION_COST_DRAG":
            criteria.append(
                FalsificationCriterion(
                    metric="cost_drag_ratio",
                    operator=">",
                    threshold=0.25,
                    rationale="Reject if transaction costs consume more than 25.0% of gross trading profits.",
                )
            )
        else:
            criteria.append(
                FalsificationCriterion(
                    metric="min_sample_size",
                    operator="<",
                    threshold=10.0,
                    rationale="Reject if statistical evaluation sample size is insufficient (< 10 completed trades).",
                )
            )

        return tuple(criteria)


@dataclass(frozen=True, slots=True)
class HypothesisGenerationResult:
    """Immutable outcome of an autonomous hypothesis generation attempt."""

    opportunity_id: str
    hypothesis_id: str | None
    outcome: GenerationOutcome
    hypothesis: StrategyHypothesis | None
    qualification: OpportunityQualificationResult | None
    regime_context: ResolvedRegimeContext | None
    errors: tuple[str, ...] = ()
    generated_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))

    def to_dict(self) -> dict[str, Any]:
        return {
            "opportunity_id": self.opportunity_id,
            "hypothesis_id": self.hypothesis_id,
            "outcome": self.outcome.value,
            "errors": list(self.errors),
            "generated_at": self.generated_at.isoformat(),
            "hypothesis": self.hypothesis.to_dict() if self.hypothesis else None,
            "qualification": self.qualification.to_dict() if self.qualification else None,
            "regime_context": self.regime_context.to_dict() if self.regime_context else None,
        }


class AutonomousHypothesisGenerator:
    """Transforms qualified StrategyOpportunity records into falsifiable StrategyHypothesis instances."""

    def __init__(
        self,
        *,
        author: str = "AUTONOMOUS_HYPOTHESIS_ENGINE",
        version: str = "1.0.0",
    ) -> None:
        self.author = author
        self.version = version

    @classmethod
    def generate_hypothesis_id(cls, opportunity: StrategyOpportunity) -> str:
        """Derive a deterministic hypothesis identifier from opportunity metadata."""
        symbol = opportunity.affected_symbols[0] if opportunity.affected_symbols else "MARKET"
        cat = opportunity.opportunity_category
        short_hash = opportunity.evidence_fingerprint[:8]
        return f"HYP-{cat}-{symbol}-{short_hash}"

    def generate_from_opportunity(
        self,
        opportunity: StrategyOpportunity,
        *,
        decision_records: Mapping[str, TradeDecisionRecord] | Sequence[TradeDecisionRecord] | None = None,
        as_of: datetime | None = None,
    ) -> HypothesisGenerationResult:
        """Execute autonomous pipeline converting an opportunity into a validated StrategyHypothesis."""
        now = as_of or datetime.now(timezone.utc)
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)

        # Step 1: Qualification
        qual_res = OpportunityQualifier.qualify(opportunity, as_of=now)
        if not qual_res.is_qualified:
            return HypothesisGenerationResult(
                opportunity_id=opportunity.opportunity_id,
                hypothesis_id=None,
                outcome=GenerationOutcome.OPPORTUNITY_NOT_QUALIFIED,
                hypothesis=None,
                qualification=qual_res,
                regime_context=None,
                errors=qual_res.rejection_reasons or qual_res.missing_information,
                generated_at=now,
            )

        # Step 2: Causal Market Regime Resolution
        regime_ctx = CausalRegimeResolver.resolve_context(
            trade_ids=opportunity.originating_diagnostics,
            decision_records=decision_records,
            diagnostic_evidence=[opportunity.observed_pattern, opportunity.potential_market_mechanism],
            as_of=now,
        )

        # Step 3: Rule Conditions & Falsification Criteria Synthesis
        try:
            entry_conds, exit_conds = RuleConditionBuilder.build_conditions_for_category(
                opportunity.opportunity_category,
                regime=regime_ctx.regime,
            )
        except Exception as exc:
            return HypothesisGenerationResult(
                opportunity_id=opportunity.opportunity_id,
                hypothesis_id=None,
                outcome=GenerationOutcome.INVALID_RULE_CONDITION,
                hypothesis=None,
                qualification=qual_res,
                regime_context=regime_ctx,
                errors=(f"Failed to build rule conditions: {exc}",),
                generated_at=now,
            )

        falsification_crit = FalsificationCriterionBuilder.build_criteria_for_category(
            opportunity.opportunity_category,
        )

        # Step 4: Construct Strategy Hypothesis Arguments
        hypo_id = self.generate_hypothesis_id(opportunity)
        symbol = opportunity.affected_symbols[0] if opportunity.affected_symbols else "NIFTY_50"
        title = f"{opportunity.opportunity_category} Filter Setup for {symbol}"
        research_q = (
            f"Can an objective rule filter targeting {opportunity.opportunity_category} "
            f"improve net expectancy on {symbol} in {regime_ctx.regime} regime under 14.0 bps friction?"
        )
        statement = (
            f"Requiring {entry_conds[0].indicator} {entry_conds[0].operator} {entry_conds[0].threshold} "
            f"for {symbol} will mitigate {opportunity.opportunity_category} failures and preserve positive net edge."
        )
        rationale = (
            f"Empirical cluster of {opportunity.occurrence_count} trade outcomes demonstrated systematic losses. "
            f"Mechanism: {opportunity.potential_market_mechanism}. "
            f"Research support score: {opportunity.research_support_score:.2f}."
        )
        expected_edge = (
            f"Reduces false entry excursions; targets win rate >= 50.0% and profit factor >= 1.05 "
            f"after accounting for 14.0 bps round-trip friction."
        )

        # Assumptions & limitations
        assumptions = [
            "14.0 bps round-trip transaction costs apply on cash equity",
            "Execution on next 5m bar open without lookahead leakage",
            f"Resolved market regime context: {regime_ctx.regime} (source: {regime_ctx.source}, confidence: {regime_ctx.confidence:.2f})",
        ]
        limitations = [
            f"Originating opportunity ID: {opportunity.opportunity_id}",
            f"Evidence confidence: {opportunity.evidence_confidence:.2f}",
        ]
        if qual_res.contradictory_evidence_references:
            limitations.append(
                f"Contradictory evidence noted: {len(qual_res.contradictory_evidence_references)} literature item(s)"
            )

        decision_iso = (as_of or opportunity.last_observed_at).isoformat()

        # Step 5: Build Hypothesis using StrategyHypothesisBuilder
        try:
            hypothesis = StrategyHypothesisBuilder.create_hypothesis(
                hypothesis_id=hypo_id,
                title=title,
                research_question=research_q,
                target_symbol=symbol,
                hypothesis_statement=statement,
                rationale=rationale,
                expected_edge=expected_edge,
                invalidation_criteria=falsification_crit,
                market="NSE_CASH",
                timeframe=opportunity.relevant_timeframes[0] if opportunity.relevant_timeframes else "5m",
                market_regime=regime_ctx.regime,
                evidence_references=qual_res.evidence_references,
                entry_conditions=entry_conds,
                exit_conditions=exit_conds,
                required_features=("close", "volume", "vwap", "adx_14", "atr_14", "rsi_14"),
                known_assumptions=assumptions,
                known_limitations=limitations,
                decision_timestamp=decision_iso,
                version=self.version,
                author=self.author,
            )
        except Exception as exc:
            return HypothesisGenerationResult(
                opportunity_id=opportunity.opportunity_id,
                hypothesis_id=hypo_id,
                outcome=GenerationOutcome.HYPOTHESIS_VALIDATION_FAILED,
                hypothesis=None,
                qualification=qual_res,
                regime_context=regime_ctx,
                errors=(f"Hypothesis construction failed: {exc}",),
                generated_at=now,
            )

        # Step 6: Validate with HypothesisValidator
        is_valid, val_errors, valid_ev, rejected_ev = HypothesisValidator.validate(
            hypothesis,
            decision_timestamp=decision_iso,
        )

        if not is_valid:
            return HypothesisGenerationResult(
                opportunity_id=opportunity.opportunity_id,
                hypothesis_id=hypo_id,
                outcome=GenerationOutcome.HYPOTHESIS_VALIDATION_FAILED,
                hypothesis=hypothesis,
                qualification=qual_res,
                regime_context=regime_ctx,
                errors=val_errors,
                generated_at=now,
            )

        return HypothesisGenerationResult(
            opportunity_id=opportunity.opportunity_id,
            hypothesis_id=hypo_id,
            outcome=GenerationOutcome.GENERATION_SUCCESS,
            hypothesis=hypothesis,
            qualification=qual_res,
            regime_context=regime_ctx,
            errors=(),
            generated_at=now,
        )


class HypothesisOrchestrator:
    """Coordinates end-to-end autonomous hypothesis generation from opportunities to store."""

    def __init__(
        self,
        *,
        opportunity_store: StrategyOpportunityStore | None = None,
        hypothesis_store: HypothesisStore | None = None,
        generator: AutonomousHypothesisGenerator | None = None,
    ) -> None:
        self.opportunity_store = opportunity_store or StrategyOpportunityStore()
        self.hypothesis_store = hypothesis_store or HypothesisStore()
        self.generator = generator or AutonomousHypothesisGenerator()
        self._last_cycle_results: list[HypothesisGenerationResult] = []

    def run_cycle(
        self,
        *,
        decision_records: Mapping[str, TradeDecisionRecord] | Sequence[TradeDecisionRecord] | None = None,
        symbol: str | None = None,
        max_opportunities: int = 25,
        as_of: datetime | None = None,
    ) -> tuple[StrategyHypothesis, ...]:
        """Execute one autonomous hypothesis generation cycle over stored opportunities.

        Idempotent: prevents duplicate hypothesis generation where identical hypothesis already exists.
        """
        now = as_of or datetime.now(timezone.utc)
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)

        # Retrieve active opportunities
        opportunities = self.opportunity_store.list_all(symbol=symbol)
        opportunities = [
            opp for opp in opportunities
            if opp.status not in {OpportunityStatus.ARCHIVED, OpportunityStatus.CONTRADICTED}
        ][:max_opportunities]

        generated_hypotheses: list[StrategyHypothesis] = []
        cycle_results: list[HypothesisGenerationResult] = []

        existing_hypotheses = {h.hypothesis_id: h for h in self.hypothesis_store.list_all()}

        for opp in opportunities:
            res = self.generator.generate_from_opportunity(
                opp,
                decision_records=decision_records,
                as_of=as_of,
            )

            if res.outcome == GenerationOutcome.GENERATION_SUCCESS and res.hypothesis is not None:
                hypo = res.hypothesis
                existing = existing_hypotheses.get(hypo.hypothesis_id)
                if existing is not None and existing.fingerprint() == hypo.fingerprint():
                    # Idempotent skip: record duplicate outcome
                    cycle_results.append(
                        HypothesisGenerationResult(
                            opportunity_id=opp.opportunity_id,
                            hypothesis_id=hypo.hypothesis_id,
                            outcome=GenerationOutcome.DUPLICATE_HYPOTHESIS,
                            hypothesis=hypo,
                            qualification=res.qualification,
                            regime_context=res.regime_context,
                            errors=("Duplicate hypothesis with identical fingerprint already registered in store",),
                            generated_at=res.generated_at,
                        )
                    )
                    continue

                self.hypothesis_store.save(hypo)
                existing_hypotheses[hypo.hypothesis_id] = hypo
                generated_hypotheses.append(hypo)
                cycle_results.append(res)
            else:
                cycle_results.append(res)

        self._last_cycle_results = cycle_results
        return tuple(generated_hypotheses)

    def last_cycle_status(self) -> dict[str, Any]:
        """Summary of the most recently executed autonomous generation cycle."""
        by_outcome: dict[str, int] = {}
        for r in self._last_cycle_results:
            by_outcome[r.outcome.value] = by_outcome.get(r.outcome.value, 0) + 1

        return {
            "total_processed": len(self._last_cycle_results),
            "outcomes": by_outcome,
            "results": [r.to_dict() for r in self._last_cycle_results],
        }


__all__ = [
    "APPROVED_FALSIFICATION_OPERATORS",
    "APPROVED_INDICATORS",
    "APPROVED_OPERATORS",
    "AutonomousHypothesisGenerator",
    "FalsificationCriterionBuilder",
    "GenerationOutcome",
    "HypothesisGenerationResult",
    "HypothesisOrchestrator",
    "RuleConditionBuilder",
]
