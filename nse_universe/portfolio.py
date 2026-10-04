"""U07 — portfolio-aware candidate gating and final ranking."""
from __future__ import annotations
from portfolio.contracts import PortfolioAction, PortfolioLimits, PortfolioSnapshot, TradeIntent
from portfolio.manager import PortfolioManager

class PortfolioCandidateGate:
    def __init__(self,limits:PortfolioLimits): self.manager=PortfolioManager(limits)
    def evaluate(self,snapshot:PortfolioSnapshot,candidates):
        approved=[]
        rejected=[]
        for c in candidates:
            side="BUY" if c.direction_hint=="LONG" else "SELL" if c.direction_hint=="SHORT" else "BUY"
            intent=TradeIntent(symbol=c.symbol,quantity=1.0,price=c.price,side=side,sector=c.sector,decision_id=f"SCAN:{c.symbol}:{c.rank}")
            decision=self.manager.evaluate(snapshot,intent)
            (approved if decision.action is PortfolioAction.APPROVE else rejected).append((c,decision))
        approved.sort(key=lambda x:x[0].opportunity_score,reverse=True)
        return tuple(approved),tuple(rejected)
