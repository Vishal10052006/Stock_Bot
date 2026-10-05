"""U03 market-universe quote acquisition using Upstox Full Market Quotes V3."""
from __future__ import annotations
import os, urllib.parse, urllib.request, json
from datetime import datetime, timezone
from .models import EquityInstrument, QuoteSnapshot

class UpstoxQuoteClient:
    def __init__(self, access_token: str|None=None, *, batch_size:int=500, timeout:int=20):
        self.access_token=(access_token or os.getenv("UPSTOX_ACCESS_TOKEN") or os.getenv("UPSTOX_API_KEY") or "").strip()
        if not self.access_token: raise ValueError("UPSTOX_ACCESS_TOKEN is required for NSE universe scanning")
        if not 1<=batch_size<=500: raise ValueError("batch_size must be 1..500")
        self.batch_size=batch_size; self.timeout=timeout
    def _get(self, keys:list[str])->dict:
        query=urllib.parse.urlencode({"instrument_key":",".join(keys)})
        req=urllib.request.Request("https://api.upstox.com/v3/market-quote/quotes?"+query,headers={"Accept":"application/json","Authorization":"Bearer "+self.access_token,"User-Agent":"STOCK_BOT/1.0"})
        with urllib.request.urlopen(req,timeout=self.timeout) as response:
            payload=json.loads(response.read().decode("utf-8"))
        if payload.get("status")!="success": raise RuntimeError(f"Upstox quote request failed: {payload}")
        return payload.get("data",{})
    def fetch(self,instruments: tuple[EquityInstrument,...])->tuple[QuoteSnapshot,...]:
        by_key={x.instrument_key:x for x in instruments}; result=[]
        for i in range(0,len(instruments),self.batch_size):
            data=self._get([x.instrument_key for x in instruments[i:i+self.batch_size]])
            for item in data.values():
                key=str(item.get("instrument_token") or "").strip(); inst=by_key.get(key)
                if inst is None: continue
                last_price = float(item.get("last_price") or 0)
                volume = float(item.get("volume") or 0)
                # Upstox can return zero-valued quote fields during pre-open,
                # market closure, or for instruments without a usable quote.
                # Do not manufacture a QuoteSnapshot from invalid market data;
                # the scanner should simply exclude that instrument.
                if last_price <= 0 or volume < 0:
                    continue
                ts=item.get("timestamp") or datetime.now(timezone.utc).isoformat()
                result.append(QuoteSnapshot(symbol=inst.symbol,instrument_key=key,timestamp=pd_timestamp(ts),last_price=last_price,prev_close=_none_float(item.get("prev_close_price")),volume=volume,average_price=_none_float(item.get("average_price")),net_change=_none_float(item.get("net_change")),total_buy_quantity=_none_float(item.get("total_buy_quantity")),total_sell_quantity=_none_float(item.get("total_sell_quantity"))))
        return tuple(result)

def pd_timestamp(value):
    import pandas as pd
    ts=pd.Timestamp(value)
    if ts.tzinfo is None: ts=ts.tz_localize("UTC")
    return ts

def _none_float(v):
    return None if v is None else float(v)
