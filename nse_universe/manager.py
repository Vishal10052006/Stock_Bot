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
NSE_ETF_URL = "https://nsearchives.nseindia.com/content/equities/eq_etfseclist.csv"
NSE_REIT_URL = "https://nsearchives.nseindia.com/content/equities/REITS_L.csv"
NSE_INVIT_URL = "https://nsearchives.nseindia.com/content/equities/INVITS_L.csv"
_ALLOWED_NSE_SERIES = {"EQ", "BE", "BZ", "SM", "ST", "SZ"}
_INVALID_IDENTITY_VALUES = {"", "N/A", "NA", "NONE", "NULL", "NAN", "-"}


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
        etf_url: str = NSE_ETF_URL,
        reit_url: str = NSE_REIT_URL,
        invit_url: str = NSE_INVIT_URL,
        cache_dir: str | Path = ".stock_bot_runtime/cache",
        timeout: int = 15,
        retries: int = 2,
    ):
        self.nse_url = nse_url
        self.upstox_url = upstox_url
        self.etf_url = etf_url
        self.reit_url = reit_url
        self.invit_url = invit_url
        self.cache_dir = Path(cache_dir)
        self.timeout = timeout
        self.retries = max(1, retries)

    @staticmethod
    def _download_urls(url: str) -> tuple[str, ...]:
        """Return the requested URL plus the legacy NSE archive host fallback.

        NSE exposes the same archive files through both nsearchives.nseindia.com
        and archives.nseindia.com. The nsearchives host can intermittently time
        out from some networks, so a scanner must not fail solely because that
        host is unavailable.
        """
        urls = [url]
        prefix = "https://nsearchives.nseindia.com/"
        if url.startswith(prefix):
            urls.append("https://archives.nseindia.com/" + url[len(prefix):])
        return tuple(dict.fromkeys(urls))

    def _download(self, url: str) -> bytes:
        last_error: Exception | None = None
        for candidate in self._download_urls(url):
            for attempt in range(self.retries):
                try:
                    req = urllib.request.Request(
                        candidate,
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
        raise RuntimeError(
            f"download failed for {url} and archive fallbacks: {last_error}"
        ) from last_error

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

    @staticmethod
    def _normalize_nse_field_name(name: object) -> str:
        """Canonicalize NSE CSV headers so spacing/BOM changes cannot break lookup."""
        return " ".join(
            str(name or "").replace("\ufeff", "").strip().upper().split()
        )

    @classmethod
    def _normalize_nse_row(cls, row: dict) -> dict[str, str]:
        """Normalize NSE row keys and scalar values without changing source data."""
        normalized: dict[str, str] = {}
        for key, value in row.items():
            if key is None:
                continue
            normalized_key = cls._normalize_nse_field_name(key)
            if not normalized_key:
                continue
            normalized[normalized_key] = str(value or "").strip()
        return normalized

    @staticmethod
    def _normalize_identity(value: object) -> str:
        """Normalize an exchange/provider identity value for deterministic matching."""
        normalized = str(value or "").strip().upper()
        return "" if normalized in _INVALID_IDENTITY_VALUES else normalized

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

    def _read_symbol_list(self, url: str, cache_name: str, *, refresh: bool) -> set[str]:
        """Read an NSE-maintained non-equity product symbol list.

        ETFs, REITs and INVITs can share NSE_EQ/EQ with ordinary shares, so
        segment/instrument_type alone is insufficient for a stock-only universe.
        """
        path = self.cache_dir / cache_name
        raw = self._cached_or_download(url, path, refresh=refresh)
        text = raw.decode("utf-8-sig", errors="replace")
        rows = csv.reader(io.StringIO(text))
        symbols: set[str] = set()
        for row in rows:
            if not row:
                continue
            symbol = str(row[0]).strip().strip('"').upper()
            if not symbol or symbol in {"SYMBOL", "SCRIP", "TRADING SYMBOL"}:
                continue
            symbols.add(symbol)
        if not symbols:
            raise ValueError(f"NSE security classification list is empty: {url}")
        return symbols

    def _read_non_stock_symbols(self, refresh: bool) -> tuple[set[str], str]:
        """Load ETF/REIT/INVIT exclusions with explicit source provenance."""
        lists = (
            (self.etf_url, "nse_etf_symbols.csv"),
            (self.reit_url, "nse_reit_symbols.csv"),
            (self.invit_url, "nse_invit_symbols.csv"),
        )
        excluded: set[str] = set()
        sources: list[str] = []
        for url, cache_name in lists:
            symbols = self._read_symbol_list(url, cache_name, refresh=refresh)
            excluded.update(symbols)
            sources.append(url)
        return excluded, ";".join(sources)

    def _read_nse(self, refresh: bool) -> list[dict[str, str]]:
        path = self.cache_dir / "nse_equity.csv"
        raw = self._cached_or_download(self.nse_url, path, refresh=refresh)
        text = raw.decode("utf-8-sig", errors="replace")
        rows = list(csv.DictReader(io.StringIO(text)))
        if not rows:
            raise ValueError("NSE equity universe CSV is empty")

        # NSE has historically exposed whitespace/BOM variations in archive
        # headers. Normalize the headers at ingestion so downstream identity
        # matching is independent of the exact CSV formatting.
        return [self._normalize_nse_row(row) for row in rows]

    @staticmethod
    def _provider_index(provider_rows: list[dict]) -> dict[str, dict]:
        by_isin: dict[str, dict] = {}
        for row in provider_rows:
            if (
                row.get("segment") == "NSE_EQ"
                and row.get("instrument_type") == "EQ"
                and row.get("isin")
            ):
                isin = NSEUniverseManager._normalize_identity(row.get("isin"))
                if isin:
                    by_isin.setdefault(isin, row)
        return by_isin

    @staticmethod
    def _provider_symbol_index(provider_rows: list[dict]) -> dict[str, dict]:
        """Index valid NSE_EQ/EQ provider rows by trading symbol."""
        by_symbol: dict[str, dict] = {}
        for row in provider_rows:
            if row.get("segment") != "NSE_EQ" or row.get("instrument_type") != "EQ":
                continue
            symbol = NSEUniverseManager._normalize_identity(row.get("trading_symbol"))
            if symbol:
                by_symbol.setdefault(symbol, row)
        return by_symbol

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

    def _from_nse(
        self,
        nse_rows: list[dict[str, str]],
        provider_rows: list[dict],
        excluded_symbols: set[str] | None = None,
    ) -> tuple[EquityInstrument, ...]:
        by_isin = self._provider_index(provider_rows)
        by_symbol = self._provider_symbol_index(provider_rows)
        instruments: list[EquityInstrument] = []
        seen: set[str] = set()
        excluded_symbols = {
            self._normalize_identity(symbol) for symbol in (excluded_symbols or set())
        }

        for raw_row in nse_rows:
            # Accept both normalized rows from _read_nse and direct unit-test
            # fixtures using the native NSE header spelling.
            row = self._normalize_nse_row(raw_row)
            series = self._normalize_identity(row.get("SERIES"))
            if series and series not in _ALLOWED_NSE_SERIES:
                continue

            symbol = self._normalize_identity(
                row.get("SYMBOL") or row.get("Symbol")
            )
            isin = self._normalize_identity(
                row.get("ISIN NUMBER")
                or row.get("ISIN")
                or row.get("ISIN_NUMBER")
            )
            if not symbol or symbol in seen or symbol in excluded_symbols:
                continue

            # ISIN is the authoritative identity when NSE supplies it.
            # Symbol matching is used only when the NSE row has no usable
            # ISIN, which keeps the resolver resilient to malformed/changed
            # NSE archive columns without allowing a conflicting ISIN match.
            provider = by_isin.get(isin) if isin else by_symbol.get(symbol)
            if provider is None:
                continue

            provider_isin = self._normalize_identity(provider.get("isin"))
            provider_symbol = self._normalize_identity(provider.get("trading_symbol"))
            if isin and provider_isin != isin:
                # Never silently resolve an NSE row to a same-symbol provider
                # instrument when the authoritative ISINs disagree.
                continue
            if not isin and provider_symbol != symbol:
                continue

            instrument = self._instrument_from_provider(provider)
            if instrument is None:
                continue

            security_type = (
                series
                if series in _ALLOWED_NSE_SERIES - {"EQ"}
                else instrument.security_type
            )
            instruments.append(
                EquityInstrument(
                    symbol=symbol,
                    name=str(row.get("NAME OF COMPANY") or instrument.name or symbol),
                    isin=isin or instrument.isin,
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

    def _from_upstox_fallback(
        self,
        provider_rows: list[dict],
        excluded_symbols: set[str] | None = None,
    ) -> tuple[EquityInstrument, ...]:
        instruments: list[EquityInstrument] = []
        seen: set[str] = set()
        excluded_symbols = {
            self._normalize_identity(symbol) for symbol in (excluded_symbols or set())
        }
        for row in provider_rows:
            if row.get("segment") != "NSE_EQ" or row.get("instrument_type") != "EQ":
                continue
            instrument = self._instrument_from_provider(row)
            if instrument is None or instrument.symbol in seen or instrument.symbol in excluded_symbols:
                continue
            instruments.append(instrument)
            seen.add(instrument.symbol)
        return tuple(sorted(instruments, key=lambda x: x.symbol))

    def refresh(self, *, refresh: bool = True) -> UniverseSnapshot:
        # Always resolve provider identities because U03 quote acquisition uses
        # Upstox instrument_key values.
        provider_rows = self._read_upstox(refresh)
        try:
            excluded_symbols, classification_source = self._read_non_stock_symbols(refresh)
        except (RuntimeError, urllib.error.URLError, TimeoutError, OSError, ValueError):
            try:
                excluded_symbols, classification_source = self._read_non_stock_symbols(refresh=False)
            except Exception:
                excluded_symbols, classification_source = set(), "UNAVAILABLE"
        source = f"UPSTOX_FALLBACK:{self.upstox_url};EXCLUSIONS:{classification_source}"
        try:
            nse_rows = self._read_nse(refresh)
            instruments = self._from_nse(nse_rows, provider_rows, excluded_symbols)
            source = (
                f"NSE:{self.nse_url};UPSTOX:{self.upstox_url};"
                f"EXCLUSIONS:{classification_source}"
            )
        except (RuntimeError, urllib.error.URLError, TimeoutError, OSError, ValueError):
            instruments = self._from_upstox_fallback(provider_rows, excluded_symbols)

        if not instruments:
            raise ValueError("NSE equity universe resolved to zero NSE_EQ/EQ instruments")

        return UniverseSnapshot(
            as_of=datetime.now(timezone.utc),
            source=source,
            instruments=instruments,
        )
