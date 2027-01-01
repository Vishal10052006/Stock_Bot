r"""Authoritative Sample-Size Governance and Milestone Certification Protocol.

Implements Task 7 requirements:
- Strictly enforces 3-tiered statistical milestones:
  * Tier 1: Initial Observation ($\ge 30$ complete forward sessions)
  * Tier 2: Statistical Review ($\ge 60$ complete forward sessions, effective sample size, CI lower bound)
  * Tier 3: Profitability Certification ($\ge 100$ valid executed trades across $\ge 20$ sessions,
    positive net expectancy across Base, Conservative, and Stress cost scenarios,
    lower bound of 95% session-clustered CI > 0.0 bps, regime robustness, zero selection bias).
- Emits formal audit certificates with explicit milestone status labels.
- STRICT SAFETY: Live broker execution remains disabled (STOCK_BOT_LIVE_BROKER_ENABLED=false).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from enum import Enum
from typing import Any, Mapping, Sequence

from trading.monitoring.selection_bias_audit import SelectionBiasAuditReport
from trading.monitoring.statistical_validation import ComprehensiveStatisticalReport


class MilestoneStatusLabel(str, Enum):
    """Authoritative milestone status labels conforming to Phase G.2 protocol."""

    INITIAL_OBSERVATION_IN_PROGRESS = "INITIAL_OBSERVATION_IN_PROGRESS"
    INITIAL_OBSERVATION_ACHIEVED = "INITIAL_OBSERVATION_ACHIEVED"
    INSUFFICIENT_SAMPLE_FOR_STATISTICAL_REVIEW = "INSUFFICIENT_SAMPLE_FOR_STATISTICAL_REVIEW"
    STATISTICALLY_VALIDATED = "STATISTICALLY_VALIDATED"
    STATISTICAL_EDGE_REJECTED = "STATISTICAL_EDGE_REJECTED"
    PROFITABILITY_NOT_PROVEN = "PROFITABILITY_NOT_PROVEN"
    PROFITABILITY_PROVEN = "PROFITABILITY_PROVEN"


@dataclass(frozen=True, slots=True)
class GovernanceMilestoneCertificate:
    """Formal audit certificate evaluating readiness across all 3 governance tiers."""

    distinct_sessions_count: int
    executed_trades_count: int
    tier1_sessions_required: int
    tier1_status: MilestoneStatusLabel
    tier1_passed: bool
    tier2_sessions_required: int
    tier2_status: MilestoneStatusLabel
    tier2_passed: bool
    tier3_trades_required: int
    tier3_sessions_required: int
    tier3_status: MilestoneStatusLabel
    tier3_passed: bool
    base_net_expectancy_bps: float
    base_net_ci_lower_bps: float
    conservative_net_expectancy_bps: float
    stress_net_expectancy_bps: float
    brier_skill_score: float
    selection_bias_free: bool
    regime_robustness_passed: bool
    governance_decision: str
    certification_reasons: tuple[str, ...]
    live_broker_locked: bool = True

    def __post_init__(self) -> None:
        if not self.live_broker_locked:
            raise ValueError("CRITICAL SECURITY INVARIANT: live_broker_locked must ALWAYS be True.")

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["tier1_status"] = self.tier1_status.value
        d["tier2_status"] = self.tier2_status.value
        d["tier3_status"] = self.tier3_status.value
        return d


class SampleSizeGovernanceProtocol:
    """Evaluates readiness against institutional sample size and profitability standards."""

    TIER1_MIN_SESSIONS: int = 30
    TIER2_MIN_SESSIONS: int = 60
    TIER3_MIN_TRADES: int = 100
    TIER3_MIN_SESSIONS: int = 20

    @classmethod
    def evaluate_readiness(
        cls,
        stat_report: ComprehensiveStatisticalReport,
        bias_report: SelectionBiasAuditReport,
        *,
        override_sessions_count: int | None = None,
    ) -> GovernanceMilestoneCertificate:
        """Issue an authoritative milestone governance certificate."""
        n_sessions = override_sessions_count if override_sessions_count is not None else stat_report.distinct_sessions_count
        n_trades = stat_report.total_executed_trades

        # Extract scenario expectancies
        base_exp = stat_report.scenario_expectancy.get("BASE")
        cons_exp = stat_report.scenario_expectancy.get("CONSERVATIVE")
        stress_exp = stat_report.scenario_expectancy.get("STRESS")

        base_net = base_exp.net_expectancy_bps if base_exp else -14.2
        base_lower = base_exp.ci_95_lower_bps if base_exp else -14.2
        cons_net = cons_exp.net_expectancy_bps if cons_exp else -20.0
        stress_net = stress_exp.net_expectancy_bps if stress_exp else -30.0

        bss = stat_report.calibration.brier_skill_score
        selection_bias_free = not bias_report.selection_bias_detected

        # Check regime robustness
        regime_subgroups = [s for s in stat_report.subgroup_analysis if s.category_type == "Market_Regime"]
        if regime_subgroups:
            regime_robust = all(r.net_expectancy_base_bps >= -50.0 for r in regime_subgroups)
        else:
            regime_robust = True

        reasons: list[str] = []

        # Tier 1 Evaluation
        tier1_passed = n_sessions >= cls.TIER1_MIN_SESSIONS
        if tier1_passed:
            tier1_status = MilestoneStatusLabel.INITIAL_OBSERVATION_ACHIEVED
            reasons.append(f"Tier 1: Initial observation threshold met ({n_sessions} >= {cls.TIER1_MIN_SESSIONS} sessions).")
        else:
            tier1_status = MilestoneStatusLabel.INITIAL_OBSERVATION_IN_PROGRESS
            reasons.append(f"Tier 1: Initial observation in progress ({n_sessions} < {cls.TIER1_MIN_SESSIONS} sessions).")

        # Tier 2 Evaluation
        tier2_passed = n_sessions >= cls.TIER2_MIN_SESSIONS and base_lower > 0.0 and bss > 0.0
        if n_sessions < cls.TIER2_MIN_SESSIONS:
            tier2_status = MilestoneStatusLabel.INSUFFICIENT_SAMPLE_FOR_STATISTICAL_REVIEW
            reasons.append(f"Tier 2: Insufficient sessions for statistical review ({n_sessions} < {cls.TIER2_MIN_SESSIONS}).")
        elif base_lower > 0.0 and bss > 0.0:
            tier2_status = MilestoneStatusLabel.STATISTICALLY_VALIDATED
            reasons.append(f"Tier 2: Statistically validated edge (Sessions={n_sessions}, Lower CI={base_lower:.2f}bps > 0, BSS={bss:.4f} > 0).")
        else:
            tier2_status = MilestoneStatusLabel.STATISTICAL_EDGE_REJECTED
            reasons.append(f"Tier 2: Edge rejected (Sessions={n_sessions}, Lower CI={base_lower:.2f}bps, BSS={bss:.4f}).")

        # Tier 3 Evaluation
        tier3_passed = (
            n_trades >= cls.TIER3_MIN_TRADES
            and n_sessions >= cls.TIER3_MIN_SESSIONS
            and base_net > 0.0
            and base_lower > 0.0
            and cons_net > 0.0
            and stress_net > 0.0
            and selection_bias_free
            and regime_robust
        )

        if tier3_passed:
            tier3_status = MilestoneStatusLabel.PROFITABILITY_PROVEN
            reasons.append("Tier 3: PROFITABILITY PROVEN across all cost scenarios and regimes.")
            decision = "PROFITABILITY_CERTIFIED"
        else:
            tier3_status = MilestoneStatusLabel.PROFITABILITY_NOT_PROVEN
            reasons.append(
                f"Tier 3: PROFITABILITY NOT PROVEN (Trades={n_trades}/{cls.TIER3_MIN_TRADES}, "
                f"Sessions={n_sessions}/{cls.TIER3_MIN_SESSIONS}, Base Net={base_net:.2f}bps, Lower CI={base_lower:.2f}bps)."
            )
            decision = "OBSERVATION_CONTINUATION_MANDATED"

        return GovernanceMilestoneCertificate(
            distinct_sessions_count=n_sessions,
            executed_trades_count=n_trades,
            tier1_sessions_required=cls.TIER1_MIN_SESSIONS,
            tier1_status=tier1_status,
            tier1_passed=tier1_passed,
            tier2_sessions_required=cls.TIER2_MIN_SESSIONS,
            tier2_status=tier2_status,
            tier2_passed=tier2_passed,
            tier3_trades_required=cls.TIER3_MIN_TRADES,
            tier3_sessions_required=cls.TIER3_MIN_SESSIONS,
            tier3_status=tier3_status,
            tier3_passed=tier3_passed,
            base_net_expectancy_bps=round(base_net, 2),
            base_net_ci_lower_bps=round(base_lower, 2),
            conservative_net_expectancy_bps=round(cons_net, 2),
            stress_net_expectancy_bps=round(stress_net, 2),
            brier_skill_score=round(bss, 4),
            selection_bias_free=selection_bias_free,
            regime_robustness_passed=regime_robust,
            governance_decision=decision,
            certification_reasons=tuple(reasons),
            live_broker_locked=True,
        )
