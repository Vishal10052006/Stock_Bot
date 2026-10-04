"""U03 — broad-market scanner over the full tradable universe."""
from __future__ import annotations
from dataclasses import dataclass
import math
from .models import EquityInstrument, QuoteSnapshot

@dataclass(frozen=True, slots=True)
class MarketScannerConfig:
    min_price: float=5.0
    min_turnover: float=5_000_000.0
    min_candidates: int=20

def _percentile(values):
    ordered=sorted(values); n=len(ordered)
    if n<=1:return {v:1.0 for v in ordered}
    return {v:i/(n-1) for i,v in enumerate(ordered)}

class MarketScanner:
    def __init__(self,config:MarketScannerConfig|None=None): self.config=config or MarketScannerConfig()
    def scan(self,instruments:tuple[EquityInstrument,...],quotes):
        by_symbol={x.symbol:x for x in instruments}; rows=[]
        for q in quotes:
            if q.symbol not in by_symbol or q.last_price<self.config.min_price: continue
            turnover=q.last_price*q.volume
            if turnover<self.config.min_turnover: continue
            change=(q.net_change/q.prev_close) if q.net_change is not None and q.prev_close else 0.0
            buy=q.total_buy_quantity or 0.0; sell=q.total_sell_quantity or 0.0
            imbalance=(buy-sell)/(buy+sell) if buy+sell>0 else 0.0
            rows.append((q,turnover,change,imbalance))
        if not rows:return []
        liq=_percentile([math.log1p(x[1]) for x in rows]); mom=_percentile([x[2] for x in rows]); abs_mom=_percentile([abs(x[2]) for x in rows])
        out=[]
        for q,turnover,change,imbalance in rows:
            liquidity=liq[math.log1p(turnover)]; market=.65*abs_mom[abs(change)]+.35*((imbalance+1)/2)
            direction="LONG" if change>0.001 else "SHORT" if change<-0.001 else "NEUTRAL"
            reasons=(("positive momentum" if direction=="LONG" else "negative momentum" if direction=="SHORT" else "neutral momentum"),"liquid")
            out.append({"instrument":by_symbol[q.symbol],"quote":q,"turnover":turnover,"change_pct":change,"liquidity_score":liquidity,"market_score":market,"direction_hint":direction,"reasons":reasons})
        return sorted(out,key=lambda x:(x["market_score"],x["liquidity_score"],abs(x["change_pct"])),reverse=True)
