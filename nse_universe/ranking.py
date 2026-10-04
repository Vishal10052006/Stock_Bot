"""U05 — deterministic candidate ranking after market + sector screening."""
from __future__ import annotations
from dataclasses import dataclass
from .models import Candidate

@dataclass(frozen=True, slots=True)
class CandidateRankingConfig:
    top_n:int=20
    market_weight:float=.45
    liquidity_weight:float=.25
    sector_weight:float=.20
    momentum_weight:float=.10
    def __post_init__(self):
        if self.top_n<=0: raise ValueError("top_n must be positive")

class CandidateRanker:
    def __init__(self,config:CandidateRankingConfig|None=None): self.config=config or CandidateRankingConfig()
    def rank(self,rows,sector_strength):
        scored=[]
        for row in rows:
            sector=row["sector"] if "sector" in row else None
            ss=sector_strength.get(sector,0.5) if sector else 0.5
            momentum=min(1.0,max(0.0,0.5+row["change_pct"]*10.0))
            score=(self.config.market_weight*row["market_score"]+self.config.liquidity_weight*row["liquidity_score"]+self.config.sector_weight*ss+self.config.momentum_weight*momentum)
            scored.append((score,row,ss))
        scored.sort(key=lambda x:(x[0],x[1]["instrument"].symbol),reverse=True)
        out=[]
        for i,(score,row,ss) in enumerate(scored[:self.config.top_n],1):
            q=row["quote"]; out.append(Candidate(rank=i,symbol=row["instrument"].symbol,instrument_key=row["instrument"].instrument_key,sector=row.get("sector"),price=q.last_price,change_pct=row["change_pct"],turnover=row["turnover"],liquidity_score=row["liquidity_score"],market_score=row["market_score"],sector_score=ss,opportunity_score=max(0,min(1,score)),direction_hint=row["direction_hint"],reasons=tuple(row["reasons"])+(("sector strength",) if ss>.66 else ())))
        return tuple(out)
