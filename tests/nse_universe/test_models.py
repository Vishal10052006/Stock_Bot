from datetime import datetime, timezone
import pandas as pd
from nse_universe.models import EquityInstrument, QuoteSnapshot, UniverseSnapshot

def test_universe_contract_is_deterministic():
    i=EquityInstrument("RELIANCE","Reliance","INE002A01018","NSE_EQ|INE002A01018")
    s=UniverseSnapshot(pd.Timestamp(datetime.now(timezone.utc)),"test",(i,))
    assert s.instruments[0].symbol=="RELIANCE"
    assert len(s.fingerprint)==64

def test_quote_contract():
    q=QuoteSnapshot("ITC","NSE_EQ|INE154A01025",pd.Timestamp(datetime.now(timezone.utc)),400,390,100000,398,10,1000,900)
    assert q.symbol=="ITC"
