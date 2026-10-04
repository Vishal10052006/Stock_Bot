"""U01 — complete NSE equity universe from Upstox BOD instrument master."""
from __future__ import annotations
from datetime import datetime, timezone
import gzip, json, os, urllib.request
from pathlib import Path
from .models import EquityInstrument, UniverseSnapshot

DEFAULT_URL="https://assets.upstox.com/market-quote/instruments/exchange/complete.json.gz"

class NSEUniverseManager:
    def __init__(self, *, source_url: str=DEFAULT_URL, cache_path: str|Path=".stock_bot_runtime/cache/upstox_complete.json.gz", timeout: int=30):
        self.source_url=source_url; self.cache_path=Path(cache_path); self.timeout=timeout
    def _read_source(self, *, refresh: bool) -> list[dict]:
        if refresh or not self.cache_path.exists():
            self.cache_path.parent.mkdir(parents=True,exist_ok=True)
            req=urllib.request.Request(self.source_url,headers={"User-Agent":"STOCK_BOT/1.0"})
            with urllib.request.urlopen(req,timeout=self.timeout) as response: raw=response.read()
            self.cache_path.write_bytes(raw)
        raw=self.cache_path.read_bytes()
        try: raw=gzip.decompress(raw)
        except OSError: pass
        payload=json.loads(raw.decode("utf-8"))
        if not isinstance(payload,list): raise ValueError("instrument master must be a JSON array")
        return payload
    def refresh(self, *, refresh: bool=True) -> UniverseSnapshot:
        rows=self._read_source(refresh=refresh); instruments=[]; seen=set()
        for row in rows:
            if not isinstance(row,dict): continue
            if row.get("segment")!="NSE_EQ" or row.get("instrument_type")!="EQ": continue
            symbol=str(row.get("trading_symbol") or "").strip().upper(); key=str(row.get("instrument_key") or "").strip(); isin=str(row.get("isin") or "").strip().upper()
            if not symbol or not key or not isin or symbol in seen: continue
            seen.add(symbol)
            instruments.append(EquityInstrument(symbol=symbol,name=str(row.get("name") or symbol),isin=isin,instrument_key=key,exchange=str(row.get("exchange") or "NSE"),segment=str(row.get("segment") or "NSE_EQ"),instrument_type=str(row.get("instrument_type") or "EQ"),security_type=str(row.get("security_type") or "NORMAL"),lot_size=float(row.get("lot_size") or 1),tick_size=float(row.get("tick_size") or 0.05)))
        instruments.sort(key=lambda x:x.symbol)
        if not instruments: raise ValueError("NSE equity universe is empty")
        return UniverseSnapshot(as_of=datetime.now(timezone.utc),source=self.source_url,instruments=tuple(instruments))
