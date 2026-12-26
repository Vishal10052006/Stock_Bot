"""Hypothesis-to-Experiment Qualification Component (Phase 4.3 Module A).

Evaluates StrategyHypothesis records from HypothesisStore to determine eligibility
for walk-forward strategy experimentation.

Verifies:
- Structural completeness and fingerprint validity.
- Whitelisted entry and exit RuleConditions (indicators, operators, thresholds).
- Measurable FalsificationCriterion specifications.
- Timeframe support and market compatibility ("NSE_CASH", "5m").
- Causal point-in-time validity and evidence provenance.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
import math
from typing import Any, Mapping, Sequence

from .generator import APPROVED_INDICATORS, APPROVED_OPERATORS
from .models import HypothesisStatus, StrategyHypothesis
from .validator import HypothesisValidator


class ExperimentQualificationStatus(str, Enum):
    """Lifecycle qualification status for strategy experimentation."""

    QUALIFIED = "QUALIFIED"
    REJECTED = "REJECTED"
    DEFERRED = "DEFERRED"


@dataclass(frozen=True, slots=True)
class ExperimentQualificationResult:
    """Immutable audit result of qualifying a StrategyHypothesis for experimentation."""

    hypothesis_id: str
    hypothesis_version: str
    hypothesis_fingerprint: str
    is_qualified: bool
    status: ExperimentQualificationStatus
    rejection_reasons: tuple[str, ...]
    missing_information: tuple[str, ...]
    required_datasets: tuple[str, ...]
    required_features: tuple[str, ...]
    required_evaluation_metrics: tuple[str, ...]
    evaluated_at: str
    details: Mapping[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "hypothesis_id": self.hypothesis_id,
            "hypothesis_version": self.hypothesis_version,
            "hypothesis_fingerprint": self.hypothesis_fingerprint,
            "is_qualified": self.is_qualified,
            "status": self.status.value,
            "rejection_reasons": list(self.rejection_reasons),
            "missing_information": list(self.missing_information),
            "required_datasets": list(self.required_datasets),
            "required_features": list(self.required_features),
            "required_evaluation_metrics": list(self.required_evaluation_metrics),
            "evaluated_at": self.evaluated_at,
            "details": dict(self.details),
        }


class ExperimentQualifier:
    """Strictly evaluates StrategyHypothesis eligibility before designing experiments."""

    SUPPORTED_MARKETS: frozenset[str] = frozenset({"NSE_CASH", "NSE"})
    SUPPORTED_TIMEFRAMES: frozenset[str] = frozenset({"5m", "5M"})

    @classmethod
    def qualify(
        cls,
        hypothesis: StrategyHypothesis,
        *,
        as_of: datetime | None = None,
    ) -> ExperimentQualificationResult:
        """Inspect and qualify a hypothesis for strategy experimentation."""
        now_iso = (as_of or datetime.now(timezone.utc)).isoformat()

        if not isinstance(hypothesis, StrategyHypothesis):
            raise TypeError("hypothesis must be a StrategyHypothesis")

        rejection_reasons: list[str] = []
        missing_info: list[str] = []

        hypo_id = hypothesis.hypothesis_id.strip() if hypothesis.hypothesis_id else ""
        hypo_version = hypothesis.version.strip() if hypothesis.version else "1.0.0"
        fp = hypothesis.fingerprint() if hasattr(hypothesis, "fingerprint") else ""

        # 1. Structural checks
        if not hypo_id:
            rejection_reasons.append("MISSING_HYPOTHESIS_ID: Hypothesis ID is empty.")
        if len(fp) != 64:
            rejection_reasons.append(f"INVALID_FINGERPRINT: Fingerprint '{fp}' is not a 64-char SHA-256 hash.")

        if hypothesis.status == HypothesisStatus.REJECTED:
            rejection_reasons.append("HYPOTHESIS_REJECTED: Hypothesis is marked REJECTED.")

        # 2. Market & Timeframe
        if hypothesis.market.strip().upper() not in cls.SUPPORTED_MARKETS:
            rejection_reasons.append(
                f"UNSUPPORTED_MARKET: Market '{hypothesis.market}' is not supported. Supported: {sorted(cls.SUPPORTED_MARKETS)}"
            )

        if hypothesis.timeframe.strip() not in cls.SUPPORTED_TIMEFRAMES:
            rejection_reasons.append(
                f"UNSUPPORTED_TIMEFRAME: Timeframe '{hypothesis.timeframe}' is not supported. Supported: {sorted(cls.SUPPORTED_TIMEFRAMES)}"
            )

        # 3. Target Symbol
        if not hypothesis.target_symbol.strip():
            missing_info.append("MISSING_TARGET_SYMBOL: Target symbol is not specified.")

        # 4. Entry and Exit Conditions
        if not hypothesis.entry_conditions:
            missing_info.append("MISSING_ENTRY_CONDITIONS: No entry conditions specified.")
        else:
            for idx, cond in enumerate(hypothesis.entry_conditions):
                ind = cond.indicator.strip().upper()
                if ind not in APPROVED_INDICATORS:
                    rejection_reasons.append(
                        f"UNSUPPORTED_INDICATOR: Entry condition #{idx} indicator '{cond.indicator}' is not approved."
                    )
                if cond.operator not in APPROVED_OPERATORS:
                    rejection_reasons.append(
                        f"PROHIBITED_OPERATOR: Entry condition #{idx} operator '{cond.operator}' is not approved."
                    )
                if isinstance(cond.threshold, (int, float)):
                    if not math.isfinite(float(cond.threshold)):
                        rejection_reasons.append(
                            f"INVALID_THRESHOLD: Entry condition #{idx} threshold must be finite."
                        )

        if not hypothesis.exit_conditions:
            missing_info.append("MISSING_EXIT_CONDITIONS: No exit conditions specified.")
        else:
            for idx, cond in enumerate(hypothesis.exit_conditions):
                ind = cond.indicator.strip().upper()
                if ind not in APPROVED_INDICATORS:
                    rejection_reasons.append(
                        f"UNSUPPORTED_INDICATOR: Exit condition #{idx} indicator '{cond.indicator}' is not approved."
                    )
                if cond.operator not in APPROVED_OPERATORS:
                    rejection_reasons.append(
                        f"PROHIBITED_OPERATOR: Exit condition #{idx} operator '{cond.operator}' is not approved."
                    )
                if isinstance(cond.threshold, (int, float)):
                    if not math.isfinite(float(cond.threshold)):
                        rejection_reasons.append(
                            f"INVALID_THRESHOLD: Exit condition #{idx} threshold must be finite."
                        )

        # 5. Invalidation Criteria
        if not hypothesis.invalidation_criteria:
            rejection_reasons.append("MISSING_FALSIFICATION_CRITERIA: Invalidation criteria must not be empty.")
        else:
            for idx, crit in enumerate(hypothesis.invalidation_criteria):
                if not crit.metric.strip():
                    rejection_reasons.append(f"INVALID_CRITERION: Metric in criterion #{idx} is empty.")
                if not math.isfinite(crit.threshold):
                    rejection_reasons.append(f"INVALID_CRITERION_THRESHOLD: Threshold in criterion #{idx} must be finite.")

        # 6. Causal and Point-in-Time Validation
        is_valid, val_errors, _valid_ev, _rej_ev = HypothesisValidator.validate(
            hypothesis,
            decision_timestamp=hypothesis.decision_timestamp,
        )
        if not is_valid:
            for err in val_errors:
                rejection_reasons.append(f"HYPOTHESIS_VALIDATION_ERROR: {err}")

        # 7. Required features and datasets
        req_features = list(hypothesis.required_features) if hypothesis.required_features else ["close", "volume", "vwap"]
        for cond in hypothesis.entry_conditions + hypothesis.exit_conditions:
            ind_lower = cond.indicator.lower()
            if ind_lower not in req_features:
                req_features.append(ind_lower)

        req_datasets = (f"{hypothesis.target_symbol.strip().upper()}_{hypothesis.timeframe.strip()}_CASH",)
        req_metrics = (
            "net_pnl",
            "gross_pnl",
            "win_rate",
            "profit_factor",
            "max_drawdown",
            "trade_count",
            "expectancy",
            "positive_fold_ratio",
        )

        # Determine final status
        if rejection_reasons:
            status = ExperimentQualificationStatus.REJECTED
            is_qualified = False
        elif missing_info:
            status = ExperimentQualificationStatus.DEFERRED
            is_qualified = False
        else:
            status = ExperimentQualificationStatus.QUALIFIED
            is_qualified = True

        return ExperimentQualificationResult(
            hypothesis_id=hypo_id,
            hypothesis_version=hypo_version,
            hypothesis_fingerprint=fp,
            is_qualified=is_qualified,
            status=status,
            rejection_reasons=tuple(rejection_reasons),
            missing_information=tuple(missing_info),
            required_datasets=req_datasets,
            required_features=tuple(sorted(set(req_features))),
            required_evaluation_metrics=req_metrics,
            evaluated_at=now_iso,
            details={
                "target_symbol": hypothesis.target_symbol,
                "timeframe": hypothesis.timeframe,
                "entry_conditions_count": len(hypothesis.entry_conditions),
                "exit_conditions_count": len(hypothesis.exit_conditions),
                "falsification_criteria_count": len(hypothesis.invalidation_criteria),
            },
        )
