from datetime import datetime, timezone
import pandas as pd
from nse_universe.models import QuoteSnapshot
from nse_universe.sectors import SectorScanner

def test_sector_scanner_uses_explicit_pit_mapping(tmp_path):
    path=tmp_path/"sector.csv"
    path.write_text(
        "symbol,sector_index_symbol,effective_from,effective_to\n"
        "AAA,NIFTY_IT,2026-01-01,\n"
        "BBB,NIFTY_IT,2026-01-01,\n",
        encoding="utf-8",
    )
    scanner=SectorScanner(path)
    ts=pd.Timestamp(datetime.now(timezone.utc))
    quotes=(
        QuoteSnapshot("AAA","NSE_EQ|AAA",ts,110,100,100000,105,10,1000,500),
        QuoteSnapshot("BBB","NSE_EQ|BBB",ts,100,100,100000,100,0,1000,500),
    )
    membership=scanner.membership(["AAA","BBB"],ts.date())
    assert membership=={"AAA":"NIFTY_IT","BBB":"NIFTY_IT"}
    strength=scanner.strength(quotes,membership)
    assert strength["NIFTY_IT"]==1.0
