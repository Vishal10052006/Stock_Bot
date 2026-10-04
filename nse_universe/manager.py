"""U01 — authoritative NSE equity universe resolved to Upstox instruments."""
from __future__ import annotations
from datetime import datetime, timezone
import csv, gzip, io, json, urllib.request
from pathlib import Path
from .models import EquityInstrument, UniverseSnapshot

NSE_EQUITY_URL="https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv"
UPSTOX_COMPLETE_URL="https://assets.upstox.com/market-quote/instruments/exchange/complete.json.gz"

class NSEUniverseManager:
    """Load NSE cash-equity listings, then resolve them to Upstox identities."""

    def __init__(
        self,
        *,
        nse_url: str=NSE_EQUITY_URL,
        upstox_url: str=UPSTOX_COMPLETE_URL,
        cache_dir: str|Path=".stock_bot_runtime/cache",
        timeout: int=30,
    ):
        self.nse_url=nse_url
        self.upstox_url=upstox_url
        self.cache_dir=Path(cache_dir)
        self.timeout=timeout

    def _download(self,url:str)->bytes:
        req=urllib.request.Request(url,headers={"User-Agent":"Mozilla/5.0 STOCK_BOT/1.0","Accept":"*/*","Accept-Language":"en-US,en;q=0.9","Referer":"https://www.nseindia.com/"})
        with urllib.request.urlopen(req,timeout=self.timeout) as response:
            return response.read()

    def _read_upstox(self,refresh:bool)->list[dict]:
        path=self.cache_dir/"upstox_complete.json.gz"
        if refresh or not path.exists():
            path.parent.mkdir(parents=True,exist_ok=True); path.write_bytes(self._download(self.upstox_url))
        raw=path.read_bytes()
        try: raw=gzip.decompress(raw)
        except OSError: pass
        payload=json.loads(raw.decode("utf-8"))
        if not isinstance(payload,list): raise ValueError("Upstox instrument master must be a JSON array")
        return payload

    def _read_nse(self,refresh:bool)->list[dict[str,str]]:
        path=self.cache_dir/"nse_equity.csv"
        if refresh or not path.exists():
            path.parent.mkdir(parents=True,exist_ok=True); path.write_bytes(self._download(self.nse_url))
        text=path.read_text(encoding="utf-8-sig",errors="replace")
        rows=list(csv.DictReader(io.StringIO(text)))
        if not rows: raise ValueError("NSE equity universe CSV is empty")
        return rows

    def refresh(self, *, refresh:bool=True)->UniverseSnapshot:
        nse_rows=self._read_nse(refresh)
        provider_rows=self._read_upstox(refresh)
        by_isin={}
        for row in provider_rows:
            if row.get("segment")=="NSE_EQ" and row.get("instrument_type")=="EQ" and row.get("isin"):
                by_isin.setdefault(str(row["isin"]).strip().upper(),row)
        instruments=[]; seen=set()
        for row in nse_rows:
            series=str(row.get(" SERIES") or row.get("SERIES") or "").strip().upper()
            if series and series not in {"EQ","BE","BZ","SM","ST","SZ"}: continue
            symbol=str(row.get("SYMBOL") or row.get("Symbol") or "").strip().upper()
            isin=str(row.get("ISIN NUMBER") or row.get("ISIN") or row.get("ISIN_NUMBER") or "").strip().upper()
            if not symbol or not isin or symbol in seen: continue
            provider=by_isin.get(isin)
            if provider is None: continue
            key=str(provider.get("instrument_key") or "").strip()
            if not key: continue
            seen.add(symbol)
            instruments.append(EquityInstrument(
                symbol=symbol,
                name=str(row.get("NAME OF COMPANY") or provider.get("name") or symbol),
                isin=isin,
                instrument_key=key,
                exchange="NSE",
                segment="NSE_EQ",
                instrument_type="EQ",
                security_type=(series if series in {"BE","BZ","BL","SM","ST","SZ"} else str(provider.get("security_type") or "NORMAL")),
                lot_size=float(provider.get("lot_size") or 1),
                tick_size=float(provider.get("tick_size") or 0.05),
            ))
        instruments.sort(key=lambda x:x.symbol)
        if not instruments: raise ValueError("NSE equity universe resolved to zero Upstox instruments")
        return UniverseSnapshot(
            as_of=datetime.now(timezone.utc),
            source=f"NSE:{self.nse_url};UPSTOX:{self.upstox_url}",
            instruments=tuple(instruments),
        )
