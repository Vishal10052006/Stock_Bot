"""U07 — explicit portfolio-aware candidate gating.

This module is a compatibility gate between candidate discovery and the
canonical V1 decision pipeline. It does not size risk or authorize execution.
A portfolio snapshot is mandatory; missing state never becomes a synthetic
zero-position portfolio.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import json

import pandas as pd

from portfolio.contracts import (
    PortfolioAction,
    PortfolioDecision,
    PortfolioLimits,
    PortfolioPosition,
    PortfolioSnapshot,
    PositionTransition,
    TradeIntent,
)
from portfolio.manager import PortfolioManager
from .models import Candidate


@dataclass(frozen=True, slots=True)
class PortfolioGateResult:
    approved: tuple[tuple[Candidate, PortfolioDecision], ...]
    rejected: tuple[tuple[Candidate, PortfolioDecision], ...]

    @property
    def approved_candidates(self) -> tuple[Candidate, ...]:
        return tuple(candidate for candidate, _ in self.approved)

    @property
    def rejected_candidates(self) -> tuple[Candidate, ...]:
        return tuple(candidate for candidate, _ in self.rejected)

    @property
    def status(self) -> str:
        return "READY" if self.approved or self.rejected else "NO_CANDIDATES"

    def as_dict(self) -> dict:
        return {
            "status": self.status,
            "approved": [
                {
                    "candidate": candidate.as_dict(),
                    "decision": _decision_dict(decision),
                }
                for candidate, decision in self.approved
            ],
            "rejected": [
                {
                    "candidate": candidate.as_dict(),
                    "decision": _decision_dict(decision),
                }
                for candidate, decision in self.rejected
            ],
        }


def _decision_dict(decision: PortfolioDecision) -> dict:
    return {
        "action": decision.action.value,
        "symbol": decision.symbol,
        "decision_id": decision.decision_id,
        "reason_code": decision.reason_code,
        "reason": decision.reason,
        "current_gross_exposure_fraction": decision.current_gross_exposure_fraction,
        "projected_gross_exposure_fraction": decision.projected_gross_exposure_fraction,
        "projected_position_count": decision.projected_position_count,
        "position_transition": decision.position_transition.value,
        "fingerprint": decision.fingerprint,
    }


def _unavailable_sector_decision(
    snapshot: PortfolioSnapshot,
    candidate: Candidate,
) -> PortfolioDecision:
    return PortfolioDecision(
        action=PortfolioAction.REJECT,
        symbol=candidate.symbol,
        decision_id=f"SCAN:{candidate.symbol}:{candidate.rank}",
        reason_code="SECTOR_CONTEXT_UNAVAILABLE",
        reason="Sector context is unavailable; sector exposure cannot be evaluated safely.",
        current_gross_exposure_fraction=snapshot.gross_exposure_fraction,
        projected_gross_exposure_fraction=snapshot.gross_exposure_fraction,
        projected_position_count=len(snapshot.positions),
        position_transition=PositionTransition.OPEN,
    )


class PortfolioCandidateGate:
    """Evaluate scanner candidates against an authoritative portfolio snapshot."""

    def __init__(self, limits: PortfolioLimits):
        self.limits = limits
        self.manager = PortfolioManager(limits)

    def evaluate(
        self,
        snapshot: PortfolioSnapshot,
        candidates: tuple[Candidate, ...] | list[Candidate],
    ) -> PortfolioGateResult:
        if not isinstance(snapshot, PortfolioSnapshot):
            raise TypeError("snapshot must be PortfolioSnapshot")

        approved = []
        rejected = []
        for candidate in candidates:
            if (
                self.limits.max_sector_exposure_fraction is not None
                and candidate.sector is None
            ):
                rejected.append(
                    (
                        candidate,
                        _unavailable_sector_decision(snapshot, candidate),
                    )
                )
                continue

            side = (
                "BUY"
                if candidate.direction_hint == "LONG"
                else "SELL"
                if candidate.direction_hint == "SHORT"
                else "BUY"
            )
            # U07 is a feasibility gate only. Quantity=1 is deliberately not
            # treated as the final Risk Engine position size.
            intent = TradeIntent(
                symbol=candidate.symbol,
                quantity=1.0,
                price=candidate.price,
                side=side,
                sector=candidate.sector,
                decision_id=f"SCAN:{candidate.symbol}:{candidate.rank}",
            )
            decision = self.manager.evaluate(snapshot, intent)
            bucket = approved if decision.action is PortfolioAction.APPROVE else rejected
            bucket.append((candidate, decision))

        approved.sort(
            key=lambda item: (-item[0].opportunity_score, item[0].symbol)
        )
        rejected.sort(
            key=lambda item: (item[1].reason_code, item[0].symbol)
        )
        return PortfolioGateResult(tuple(approved), tuple(rejected))


def load_portfolio_snapshot(path: str | Path) -> PortfolioSnapshot:
    """Load an explicit decision-time portfolio snapshot from JSON.

    The file is an input contract, not an account connector. No missing field
    receives a production default.
    """
    source_path = Path(path)
    payload = json.loads(source_path.read_text(encoding="utf-8"))
    required = {"as_of", "equity", "positions"}
    missing = sorted(required - payload.keys())
    if missing:
        raise ValueError(f"portfolio snapshot missing fields: {missing}")

    positions = tuple(
        PortfolioPosition(
            symbol=item["symbol"],
            quantity=float(item["quantity"]),
            mark_price=float(item["mark_price"]),
            sector=item.get("sector"),
        )
        for item in payload["positions"]
    )
    return PortfolioSnapshot(
        as_of=pd.Timestamp(payload["as_of"]),
        equity=float(payload["equity"]),
        positions=positions,
    )


__all__ = [
    "PortfolioCandidateGate",
    "PortfolioGateResult",
    "load_portfolio_snapshot",
]
