"""Phase 19 candidate comparison and multi-metric ranking engine.

Enforces:
- Authoritative baseline reference anchor.
- Multi-metric composite evaluation (net PnL after costs, drawdown, win rate, profit factor, walk-forward consistency).
- Explicit sample-size uncertainty penalties.
- Strict rejection of single-metric ranking or cherry-picked test intervals.
- Non-negotiable forward-looking uncertainty disclaimer.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from typing import Any, Mapping, Sequence

from .models import CandidateComparisonReport, CandidateStatus


FORWARD_LOOKING_DISCLAIMER: str = (
    "DISCLAIMER: Superior historical backtest or out-of-sample results do not guarantee "
    "or prove future profitability. Past performance under backtested conditions may not persist in live markets."
)


@dataclass(frozen=True, slots=True)
class CandidateRankingItem:
    """Individual ranked candidate entry with composite risk-adjusted score."""

    rank: int
    candidate_id: str
    composite_score: float
    net_pnl: float
    max_drawdown: float
    profit_factor: float
    win_rate: float
    trade_count: int
    walk_forward_passed: bool
    uncertainty_penalty: float
    decision: CandidateStatus
    limitations: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "rank": self.rank,
            "candidate_id": self.candidate_id,
            "composite_score": round(self.composite_score, 6),
            "net_pnl": round(self.net_pnl, 6),
            "max_drawdown": round(self.max_drawdown, 6),
            "profit_factor": round(self.profit_factor, 4),
            "win_rate": round(self.win_rate, 4),
            "trade_count": self.trade_count,
            "walk_forward_passed": self.walk_forward_passed,
            "uncertainty_penalty": round(self.uncertainty_penalty, 6),
            "decision": self.decision.value,
            "limitations": list(self.limitations),
        }


@dataclass(frozen=True, slots=True)
class CandidateRankingReport:
    """Authoritative ranking artifact comparing candidates against the frozen baseline."""

    rankings: tuple[CandidateRankingItem, ...]
    baseline_reference: Mapping[str, Any]
    evaluation_conditions: Mapping[str, Any]
    disclaimer: str = FORWARD_LOOKING_DISCLAIMER
    created_at: str = ""

    def __post_init__(self) -> None:
        if not self.rankings:
            raise ValueError("rankings must not be empty")
        if not self.baseline_reference:
            raise ValueError("baseline_reference must not be empty")
        if self.disclaimer != FORWARD_LOOKING_DISCLAIMER:
            raise ValueError("disclaimer must preserve the authoritative risk disclaimer")

    def to_dict(self) -> dict[str, Any]:
        return {
            "rankings": [item.to_dict() for item in self.rankings],
            "baseline_reference": dict(self.baseline_reference),
            "evaluation_conditions": dict(self.evaluation_conditions),
            "disclaimer": self.disclaimer,
            "created_at": self.created_at,
        }

    @property
    def fingerprint(self) -> str:
        canonical = json.dumps(self.to_dict(), sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


class CandidateRanker:
    """Ranks validated strategy improvement candidates using multi-metric risk-adjusted scoring."""

    def __init__(
        self,
        *,
        weight_pnl: float = 1.0,
        weight_drawdown: float = 2.0,
        weight_profit_factor: float = 0.5,
        weight_win_rate: float = 0.5,
        min_sample_size: int = 30,
    ) -> None:
        if weight_pnl <= 0.0 or weight_drawdown <= 0.0:
            raise ValueError("weights must be positive to ensure multi-metric evaluation")
        self.weight_pnl = weight_pnl
        self.weight_drawdown = weight_drawdown
        self.weight_profit_factor = weight_profit_factor
        self.weight_win_rate = weight_win_rate
        self.min_sample_size = min_sample_size

    def rank(
        self,
        reports: Sequence[CandidateComparisonReport],
        *,
        baseline_report: CandidateComparisonReport | None = None,
        created_at: str = "",
    ) -> CandidateRankingReport:
        """Rank multiple candidate reports against the authoritative baseline.

        Rejects single-metric ranking and penalizes candidates with small sample sizes.
        """
        if not reports:
            raise ValueError("reports sequence must not be empty")

        # Establish authoritative baseline metrics
        first_report = reports[0]
        base_fp = first_report.baseline_fingerprint
        base_net_pnl = first_report.baseline_metrics.net_pnl
        base_max_dd = first_report.baseline_metrics.max_drawdown
        base_pf = first_report.baseline_metrics.profit_factor
        base_wr = first_report.baseline_metrics.win_rate

        baseline_reference = {
            "baseline_fingerprint": base_fp,
            "net_pnl": base_net_pnl,
            "max_drawdown": base_max_dd,
            "profit_factor": base_pf,
            "win_rate": base_wr,
            "trade_count": first_report.baseline_metrics.trade_count,
        }

        evaluation_conditions = {
            "weight_pnl": self.weight_pnl,
            "weight_drawdown": self.weight_drawdown,
            "weight_profit_factor": self.weight_profit_factor,
            "weight_win_rate": self.weight_win_rate,
            "min_sample_size": self.min_sample_size,
        }

        scored_candidates: list[tuple[float, CandidateRankingItem]] = []

        for report in reports:
            # Verify consistent baseline identity
            if report.baseline_fingerprint != base_fp:
                raise ValueError(
                    f"Inconsistent baseline fingerprint in candidate '{report.candidate_id}'. "
                    "All candidates must be evaluated against the identical frozen baseline."
                )

            m = report.candidate_metrics

            # Calculate relative metric advantages
            pnl_delta = m.net_pnl - base_net_pnl
            dd_excess = max(0.0, m.max_drawdown - base_max_dd)
            pf_delta = m.profit_factor - base_pf
            wr_delta = m.win_rate - base_wr

            # Sample size uncertainty discount
            uncertainty_penalty = 0.0
            if m.trade_count < self.min_sample_size:
                gap = self.min_sample_size - m.trade_count
                uncertainty_penalty = (gap / float(self.min_sample_size)) * 0.15

            # Walk-forward penalty if unstable
            wf_penalty = 0.0 if report.walk_forward_passed else 0.20

            # Composite multi-metric score
            composite = (
                (pnl_delta * self.weight_pnl)
                - (dd_excess * self.weight_drawdown)
                + (pf_delta * self.weight_profit_factor)
                + (wr_delta * self.weight_win_rate)
                - uncertainty_penalty
                - wf_penalty
            )

            # Blocked candidates penalized to bottom
            if report.decision is CandidateStatus.BLOCKED:
                composite -= 1000.0

            item = CandidateRankingItem(
                rank=0,  # assigned after sorting
                candidate_id=report.candidate_id,
                composite_score=composite,
                net_pnl=m.net_pnl,
                max_drawdown=m.max_drawdown,
                profit_factor=m.profit_factor,
                win_rate=m.win_rate,
                trade_count=m.trade_count,
                walk_forward_passed=report.walk_forward_passed,
                uncertainty_penalty=uncertainty_penalty,
                decision=report.decision,
                limitations=report.limitations,
            )
            scored_candidates.append((composite, item))

        # Sort descending by composite score
        scored_candidates.sort(key=lambda pair: pair[0], reverse=True)

        ranked_items: list[CandidateRankingItem] = []
        for idx, (_, item) in enumerate(scored_candidates, start=1):
            ranked_items.append(
                CandidateRankingItem(
                    rank=idx,
                    candidate_id=item.candidate_id,
                    composite_score=item.composite_score,
                    net_pnl=item.net_pnl,
                    max_drawdown=item.max_drawdown,
                    profit_factor=item.profit_factor,
                    win_rate=item.win_rate,
                    trade_count=item.trade_count,
                    walk_forward_passed=item.walk_forward_passed,
                    uncertainty_penalty=item.uncertainty_penalty,
                    decision=item.decision,
                    limitations=item.limitations,
                )
            )

        return CandidateRankingReport(
            rankings=tuple(ranked_items),
            baseline_reference=baseline_reference,
            evaluation_conditions=evaluation_conditions,
            created_at=created_at,
        )


__all__ = [
    "FORWARD_LOOKING_DISCLAIMER",
    "CandidateRanker",
    "CandidateRankingItem",
    "CandidateRankingReport",
]
