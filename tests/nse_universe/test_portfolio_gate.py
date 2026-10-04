import json
from datetime import datetime, timezone

import pandas as pd
import pytest

from nse_universe.models import Candidate
from nse_universe.portfolio import PortfolioCandidateGate, load_portfolio_snapshot
from portfolio.contracts import PortfolioLimits, PortfolioAction, PortfolioSnapshot


def _candidate(symbol="AAA", sector="IT", score=0.9):
    return Candidate(
        rank=1,
        symbol=symbol,
        instrument_key=f"NSE_EQ|{symbol}",
        sector=sector,
        price=100.0,
        change_pct=0.02,
        turnover=1_000_000.0,
        liquidity_score=0.8,
        market_score=0.9,
        sector_score=0.8,
        opportunity_score=score,
        direction_hint="LONG",
        reasons=("momentum",),
        sector_status="AVAILABLE" if sector else "UNAVAILABLE",
    )


def _snapshot(tmp_path, positions=()):
    path = tmp_path / "portfolio.json"
    path.write_text(
        json.dumps(
            {
                "as_of": datetime(2026, 10, 4, tzinfo=timezone.utc).isoformat(),
                "equity": 100_000,
                "positions": list(positions),
            }
        ),
        encoding="utf-8",
    )
    return load_portfolio_snapshot(path)


def test_u07_approves_candidate_when_explicit_portfolio_allows(tmp_path):
    snapshot = _snapshot(tmp_path)
    result = PortfolioCandidateGate(
        PortfolioLimits(max_positions=3, max_gross_exposure_fraction=0.5)
    ).evaluate(snapshot, (_candidate(),))

    assert result.approved_candidates[0].symbol == "AAA"
    assert result.approved[0][1].action is PortfolioAction.APPROVE


def test_u07_rejects_new_position_at_position_limit(tmp_path):
    snapshot = _snapshot(
        tmp_path,
        [
            {
                "symbol": "INFY",
                "quantity": 10,
                "mark_price": 1500,
                "sector": "IT",
            }
        ],
    )
    result = PortfolioCandidateGate(
        PortfolioLimits(max_positions=1)
    ).evaluate(snapshot, (_candidate(),))

    assert not result.approved_candidates
    assert result.rejected[0][1].reason_code == "MAX_POSITIONS"


def test_u07_rejects_missing_sector_when_sector_limit_is_active(tmp_path):
    snapshot = _snapshot(tmp_path)
    result = PortfolioCandidateGate(
        PortfolioLimits(max_sector_exposure_fraction=0.4)
    ).evaluate(snapshot, (_candidate(sector=None),))

    assert result.rejected[0][1].reason_code == "SECTOR_CONTEXT_UNAVAILABLE"


def test_u07_requires_an_authoritative_snapshot():
    with pytest.raises(TypeError):
        PortfolioCandidateGate(PortfolioLimits()).evaluate(
            None,
            (_candidate(),),
        )


def test_u07_result_is_deterministically_ranked(tmp_path):
    snapshot = _snapshot(tmp_path)
    candidates = (
        _candidate("AAA", score=0.7),
        _candidate("BBB", score=0.95),
    )
    result = PortfolioCandidateGate(PortfolioLimits()).evaluate(
        snapshot,
        candidates,
    )

    assert [candidate.symbol for candidate in result.approved_candidates] == [
        "BBB",
        "AAA",
    ]
