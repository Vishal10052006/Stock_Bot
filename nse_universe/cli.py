"""CLI for the whole-NSE candidate scanner; observation only."""
from __future__ import annotations
import argparse
from .pipeline import NSECandidatePipeline

def main(argv=None):
 p=argparse.ArgumentParser(description="STOCK_BOT whole-NSE equity scanner"); p.add_argument("--top",type=int,default=20); p.add_argument("--no-refresh",action="store_true")
 a=p.parse_args(argv); pipe=NSECandidatePipeline(); result=pipe.run(refresh_universe=not a.no_refresh)
 print("="*80); print("STOCK_BOT — WHOLE NSE EQUITY SCAN"); print(f"Universe: {len(result.universe.instruments):,} | Tradable: {result.tradable_count:,} | Quotes: {len(result.quotes):,}"); print("="*80)
 for c in result.candidates[:a.top]: print(f"#{c.rank:02d} {c.symbol:<16} {c.direction_hint:<7} score={c.opportunity_score:.3f} chg={c.change_pct*100:+.2f}% turnover=₹{c.turnover:,.0f} sector={c.sector or 'UNAVAILABLE'}")
 print("Broker execution: LOCKED | Human review required"); return 0
if __name__=="__main__": raise SystemExit(main())
