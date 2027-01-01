"""Phase 5 Meta-Labeling Hard Gate Evaluator.

Guarantees:
- Enforces 4 non-negotiable gates before accepting a Phase 5 meta-model:
  1. Parent Phase 4 strategy holds EdgeGate == ACCEPTED status (blocks promotion if REJECTED).
  2. OOS net expectancy strictly improves over the unfiltered Phase 4 base strategy.
  3. Calibration quality passes: ECE <= max_ece (default 0.05) AND oof_brier < base_rate_brier.
  4. Statistically meaningful sample remains after abstention (remaining_trades >= min_remaining_trades
     AND retention_ratio >= min_retention_ratio).
- Explicitly rejects higher-win-rate illusions when net expectancy does not improve or sample collapses.

Does not guarantee:
- Live execution authorization (STOCK_BOT_LIVE_BROKER_ENABLED remains false).
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from alpha.router import Phase4PromotionGuard
from edge_validation.models import EdgeStatus
from ml.meta_pipeline import MetaPipelineResult


@dataclass(frozen=True, slots=True)
class MetaGateRules:
    max_ece: float = 0.05
    min_remaining_trades: int = 100
    min_retention_ratio: float = 0.25
    require_positive_meta_net_exp: bool = True


@dataclass(frozen=True, slots=True)
class MetaGateReport:
    decision: str                    # "ACCEPTED" | "REJECTED"
    parent_phase4_status: str
    failed_rules: tuple[str, ...]
    base_oos_net_exp_bps: float
    meta_oos_net_exp_bps: float
    base_win_rate: float
    meta_win_rate: float
    oof_ece: float
    oof_brier: float
    base_rate_brier: float
    chosen_threshold: float
    remaining_trades: int
    total_trades: int
    retention_ratio: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def evaluate_phase5_meta_gate(
    meta_result: MetaPipelineResult,
    *,
    parent_playbook_id: str,
    parent_phase4_status: EdgeStatus | str | None = None,
    rules: MetaGateRules | None = None,
    promotion_guard: Phase4PromotionGuard | None = None,
) -> MetaGateReport:
    """Evaluate a Phase 5 meta-model against the 4 mandatory acceptance gates."""
    r = rules or MetaGateRules()
    guard = promotion_guard or Phase4PromotionGuard()
    p4_check = guard.check_playbook(parent_playbook_id, status_override=parent_phase4_status)

    failed: list[str] = []
    if not p4_check.allowed:
        failed.append(f"PARENT_PHASE4_{p4_check.parent_decision}")

    if meta_result.meta_oos_net_exp_bps <= meta_result.base_oos_net_exp_bps:
        if meta_result.meta_win_rate > meta_result.base_win_rate:
            failed.append("HIGHER_WIN_RATE_WITHOUT_NET_EXP_IMPROVEMENT")
        else:
            failed.append("NO_NET_EXPECTANCY_IMPROVEMENT")

    if r.require_positive_meta_net_exp and meta_result.meta_oos_net_exp_bps <= 0.0:
        failed.append("NON_POSITIVE_META_NET_EXP")

    if meta_result.oof_ece > r.max_ece:
        failed.append(f"ECE_TOO_HIGH({meta_result.oof_ece:.4f}>{r.max_ece:.4f})")

    if meta_result.oof_brier >= meta_result.base_rate_brier:
        failed.append(f"BRIER_NOT_BETTER_THAN_BASE_RATE({meta_result.oof_brier:.4f}>={meta_result.base_rate_brier:.4f})")

    if meta_result.remaining_trades < r.min_remaining_trades:
        failed.append(f"SAMPLE_COLLAPSED_COUNT({meta_result.remaining_trades}<{r.min_remaining_trades})")

    if meta_result.retention_ratio < r.min_retention_ratio:
        failed.append(f"SAMPLE_COLLAPSED_RATIO({meta_result.retention_ratio:.4f}<{r.min_retention_ratio:.4f})")

    decision = "ACCEPTED" if not failed else "REJECTED"
    return MetaGateReport(
        decision=decision,
        parent_phase4_status=p4_check.parent_decision,
        failed_rules=tuple(failed),
        base_oos_net_exp_bps=meta_result.base_oos_net_exp_bps,
        meta_oos_net_exp_bps=meta_result.meta_oos_net_exp_bps,
        base_win_rate=meta_result.base_win_rate,
        meta_win_rate=meta_result.meta_win_rate,
        oof_ece=meta_result.oof_ece,
        oof_brier=meta_result.oof_brier,
        base_rate_brier=meta_result.base_rate_brier,
        chosen_threshold=meta_result.chosen_threshold,
        remaining_trades=meta_result.remaining_trades,
        total_trades=meta_result.total_trades,
        retention_ratio=meta_result.retention_ratio,
    )


__all__ = [
    "MetaGateReport",
    "MetaGateRules",
    "evaluate_phase5_meta_gate",
]
