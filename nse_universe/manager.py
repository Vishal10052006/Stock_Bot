"""U01 — NSE cash-equity universe with resilient provider resolution."""
from __future__ import annotations

import csv
import gzip
import io
import json
import os
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from .models import EquityInstrument, UniverseSnapshot

NSE_EQUITY_URL = "https://nsearchives.nseindia.com/content/equities/EQUITY_L.csv"
UPSTOX_COMPLETE_URL = "https://assets.upstox.com/market-quote/instruments/exchange/complete.json.gz"
_ALLOWED_NSE_SERIES = {"EQ", "BE", "BZ", "SM", "ST", "SZ"}


class NSEUniverseManager:
    """Load the NSE cash-equity universe and resolve provider instrument keys.

    The preferred source is NSE's official equity list. If NSE's archive is
    temporarily unreachable, the complete Upstox instrument master is used as
    an operational fallback and still restricted to NSE_EQ/EQ instruments.
    This keeps the scanner functional while making the fallback explicit in
    the UniverseSnapshot source field.
    """

    def __init__(
        self,
        *,
        nse_url: str = NSE_EQUITY_URL,
        upstox_url: str = UPSTOX_COMPLETE_URL,
        cache_dir: str | Path = ".stock_bot_runtime/cache",
        timeout: int = 15,
        retries: int = 2,
    ):
        self.nse_url = nse_url
        self.upstox_url = upstox_url
        self.cache_dir = Path(cache_dir)
        self.timeout = timeout
        self.retries = max(1, retries)

    def _download(self, url: str) -> bytes:
        last_error: Exception | None = None
        for attempt in range(self.retries):
            try:
                req = urllib.request.Request(
                    url,
                    headers={
                        "User-Agent": "Mozilla/5.0 STOCK_BOT/1.0",
                        "Accept": "*/*",
                        "Accept-Language": "en-US,en;q=0.9",
                        "Referer": "https://www.nseindia.com/",
                        "Connection": "close",
                    },
                )
                with urllib.request.urlopen(req, timeout=self.timeout) as response:
                    return response.read()
            except (TimeoutError, urllib.error.URLError, OSError) as exc:
                last_error = exc
                if attempt + 1 < self.retries:
                    time.sleep(0.5 * (attempt + 1))
        raise RuntimeError(f"download failed for {url}: {last_error}") from last_error

    def _cached_or_download(self, url: str, path: Path, *, refresh: bool) -> bytes:
        if not refresh and path.exists():
            return path.read_bytes()
        try:
            raw = self._download(url)
        except RuntimeError:
            if path.exists():
                return path.read_bytes()
            raise
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
        return raw

    def _read_upstox(self, refresh: bool) -> list[dict]:
        path = self.cache_dir / "upstox_complete.json.gz"
        raw = self._cached_or_download(self.upstox_url, path, refresh=refresh)
        try:
            raw = gzip.decompress(raw)
        except OSError:
            pass
        payload = json.loads(raw.decode("utf-8"))
        if not isinstance(payload, list):
            raise ValueError("Upstox instrument master must be a JSON array")
        return payload

    def _read_nse(self, refresh: bool) -> list[dict[str, str]]:
        path = self.cache_dir / "nse_equity.csv"
        raw = self._cached_or_download(self.nse_url, path, refresh=refresh)
        text = raw.decode("utf-8-sig", errors="replace")
        rows = list(csv.DictReader(io.StringIO(text)))
        if not rows:
            raise ValueError("NSE equity universe CSV is empty")
        return rows

    @staticmethod
    def _provider_index(provider_rows: list[dict]) -> dict[str, dict]:
        by_isin: dict[str, dict] = {}
        for row in provider_rows:
            if (
                row.get("segment") == "NSE_EQ"
                and row.get("instrument_type") == "EQ"
                and row.get("isin")
            ):
                by_isin.setdefault(str(row["isin"]).strip().upper(), row)
        return by_isin

    @staticmethod
    def _instrument_from_provider(row: dict) -> EquityInstrument | None:
        symbol = str(row.get("trading_symbol") or "").strip().upper()
        isin = str(row.get("isin") or "").strip().upper()
        key = str(row.get("instrument_key") or "").strip()
        if not symbol or not isin or not key:
            return None
        return EquityInstrument(
            symbol=symbol,
            name=str(row.get("name") or symbol),
            isin=isin,
            instrument_key=key,
            exchange="NSE",
            segment="NSE_EQ",
            instrument_type="EQ",
            security_type=str(row.get("security_type") or "NORMAL"),
            lot_size=float(row.get("lot_size") or 1),
            tick_size=float(row.get("tick_size") or 0.05),
        )

    def _from_nse(self, nse_rows: list[dict[str, str]], provider_rows: list[dict]) -> tuple[EquityInstrument, ...]:
        by_isin = self._provider_index(provider_rows)
        instruments: list[EquityInstrument] = []
        seen: set[str] = set()
        for row in nse_rows:
            series = str(row.get(" SERIES") or row.get("SERIES") or "").strip().upper()
            if series and series not in _ALLOWED_NSE_SERIES:
                continue
            symbol = str(row.get("SYMBOL") or row.get("Symbol") or "").strip().upper()
            isin = str(
                row.get("ISIN NUMBER")
                or row.get("ISIN")
                or row.get("ISIN_NUMBER")
                or ""
            ).strip().upper()
            if not symbol or not isin or symbol in seen:
                continue
            provider = by_isin.get(isin)
            if provider is None:
                continue
            instrument = self._instrument_from_provider(provider)
            if instrument is None:
                continue
            security_type = series if series in _ALLOWED_NSE_SERIES - {"EQ"} else instrument.security_type
            instruments.append(
                EquityInstrument(
                    symbol=symbol,
                    name=str(row.get("NAME OF COMPANY") or instrument.name or symbol),
                    isin=isin,
                    instrument_key=instrument.instrument_key,
                    exchange="NSE",
                    segment="NSE_EQ",
                    instrument_type="EQ",
                    security_type=security_type,
                    lot_size=instrument.lot_size,
                    tick_size=instrument.tick_size,
                )
            )
            seen.add(symbol)
        return tuple(sorted(instruments, key=lambda x: x.symbol))

    def _from_upstox_fallback(self, provider_rows: list[dict]) -> tuple[EquityInstrument, ...]:
        instruments: list[EquityInstrument] = []
        seen: set[str] = set()
        for row in provider_rows:
            if row.get("segment") != "NSE_EQ" or row.get("instrument_type") != "EQ":
                continue
            instrument = self._instrument_from_provider(row)
            if instrument is None or instrument.symbol in seen:
                continue
            instruments.append(instrument)
            seen.add(instrument.symbol)
        return tuple(sorted(instruments, key=lambda x: x.symbol))

    def refresh(self, *, refresh: bool = True) -> UniverseSnapshot:
        # Always resolve provider identities because U03 quote acquisition uses
        # Upstox instrument_key values.
        provider_rows = self._read_upstox(refresh)
        source = f"UPSTOX_FALLBACK:{self.upstox_url}"
        try:
            nse_rows = self._read_nse(refresh)
            instruments = self._from_nse(nse_rows, provider_rows)
            source = f"NSE:{self.nse_url};UPSTOX:{self.upstox_url}"
        except (RuntimeError, urllib.error.URLError, TimeoutError, OSError, ValueError):
            instruments = self._from_upstox_fallback(provider_rows)

        if not instruments:
            raise ValueError("NSE equity universe resolved to zero NSE_EQ/EQ instruments")

        return UniverseSnapshot(
            as_of=datetime.now(timezone.utc),
            source=source,
            instruments=instruments,
        )
