import pandas as pd
from nse_universe.models import Candidate
from nse_universe.portfolio import PortfolioCandidateGate
from portfolio.contracts import PortfolioLimits, PortfolioSnapshot

def test_portfolio_gate_rejects_when_position_limit_is_reached():
    c=Candidate(1,"AAA","NSE_EQ|AAA",None,100,0.02,1e8,.8,.8,.5,.8,"LONG")
    snapshot=PortfolioSnapshot(pd.Timestamp("2026-10-04T05:00:00Z"),100000,())
    gate=PortfolioCandidateGate(PortfolioLimits(max_positions=1))
    approved,rejected=gate.evaluate(snapshot,(c,))
    assert len(approved)==1 and not rejected
