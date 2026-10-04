from datetime import datetime, timezone
import pandas as pd
from nse_universe.models import EquityInstrument, QuoteSnapshot
from nse_universe.scanner import MarketScanner, MarketScannerConfig
from nse_universe.ranking import CandidateRanker, CandidateRankingConfig

def test_scanner_and_ranker_produce_ranked_candidates():
    instruments=tuple(EquityInstrument(s,s,s,f"NSE_EQ|{s}") for s in ("AAA","BBB","CCC"))
    ts=pd.Timestamp(datetime.now(timezone.utc))
    quotes=tuple(QuoteSnapshot(
        s,f"NSE_EQ|{s}",ts,100+i,95,1_000_000*(i+1),100+i,5+i,10000,5000
    ) for i,s in enumerate(("AAA","BBB","CCC")))
    rows=MarketScanner(MarketScannerConfig(min_turnover=1)).scan(instruments,quotes)
    assert len(rows)==3
    candidates=CandidateRanker(CandidateRankingConfig(top_n=2)).rank(rows,{"NIFTY_IT":1.0})
    assert len(candidates)==2
    assert candidates[0].rank==1
