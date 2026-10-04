"""U04 — point-in-time sector strength; no sector inference."""
from __future__ import annotations
from datetime import date
from pathlib import Path
from market.data.context.sector_mapping_io import load_sector_mappings_csv
from market.data.context.sector_membership import PointInTimeSectorMembershipProvider

class SectorScanner:
    def __init__(self,mapping_path: str|Path="data/reference/nse/sector_membership/sector_membership.csv"):
        self.mapping_path=Path(mapping_path)
        self.provider=PointInTimeSectorMembershipProvider(load_sector_mappings_csv(self.mapping_path))
    def membership(self,symbols,as_of:date)->dict[str,str|None]:
        return {r.symbol:r.sector_index_symbol for r in self.provider.resolve_many(symbols=symbols,as_of=as_of,require_complete=False)}
    def strength(self,quotes,membership):
        groups={}
        for q in quotes:
            sector=membership.get(q.symbol)
            if not sector: continue
            change=(q.net_change/q.prev_close) if q.net_change is not None and q.prev_close else 0.0
            groups.setdefault(sector,[]).append(change)
        if not groups:return {}
        raw={s:(sum(v)/len(v),sum(x>0 for x in v)/len(v),len(v)) for s,v in groups.items()}
        ordered=sorted(raw,key=lambda s:(raw[s][0],raw[s][1],raw[s][2]),reverse=True)
        n=len(ordered)
        return {s:1.0-(i/(max(n-1,1))) if n>1 else 1.0 for i,s in enumerate(ordered)}
