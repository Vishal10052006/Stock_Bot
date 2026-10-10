"""M20.2 — Live Upstox market-data ingestion and real-time candle pipeline."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import os
import sys
from typing import Any, Mapping
from urllib.parse import quote
import requests

DEFAULT_INSTRUMENT_MAP = {
    "ITC": "NSE_EQ|INE154A01025",
    "RELIANCE": "NSE_EQ|INE002A01018",
    "TCS": "NSE_EQ|INE467B01029",
    "EICHERMOT": "NSE_EQ|INE066A01013",
    "HDFCBANK": "NSE_EQ|INE040A01034",
}


class MaahiMarketFeed:
    """Real-time Upstox market-data boundary for Maahi."""

    def __init__(
        self,
        *,
        access_token: str | None = None,
        instrument_map: Mapping[str, str] | None = None,
        session: requests.Session | None = None,
        timeout: float = 4.0,
    ) -> None:
        if access_token is None:
            self.access_token = os.getenv("UPSTOX_ACCESS_TOKEN", "").strip()
        else:
            self.access_token = access_token.strip()
        self.instrument_map = dict(instrument_map or DEFAULT_INSTRUMENT_MAP)
        self.session = session or requests.Session()
        self.timeout = timeout
        self._candle_cache: dict[str, list[dict[str, Any]]] = {}

    def is_configured(self) -> bool:
        return bool(self.access_token)

    def fetch_quotes(self, symbols: list[str] | None = None) -> dict[str, float]:
        """Fetch real-time LTP quotes for requested symbols."""
        if not self.access_token:
            return {}

        target_symbols = symbols or list(self.instrument_map.keys())
        keys = [self.instrument_map[s] for s in target_symbols if s in self.instrument_map]
        if not keys:
            return {}

        headers = {
            "Authorization": f"Bearer {self.access_token}",
            "Accept": "application/json",
        }
        params = {"instrument_key": ",".join(keys)}

        try:
            resp = self.session.get(
                "https://api.upstox.com/v3/market-quote/quotes",
                headers=headers,
                params=params,
                timeout=self.timeout,
            )
            if resp.status_code != 200:
                return {}

            data = resp.json().get("data", {})
            result: dict[str, float] = {}
            for sym in target_symbols:
                key = self.instrument_map.get(sym)
                if not key:
                    continue
                item = data.get(key) or data.get(f"NSE_EQ:{sym}") or {}
                ltp = item.get("last_price")
                if ltp is not None:
                    try:
                        result[sym] = float(ltp)
                    except (ValueError, TypeError):
                        pass
            return result
        except Exception:
            return {}

    def fetch_candles(
        self,
        symbol: str,
        *,
        timeframe_minutes: int = 5,
        lookback_days: int = 2,
    ) -> list[dict[str, Any]]:
        """Fetch real chronological OHLCV candles directly from Upstox V3."""
        if not self.access_token or symbol not in self.instrument_map:
            return self._candle_cache.get(symbol, [])

        instrument_key = self.instrument_map[symbol]
        encoded = quote(instrument_key, safe="")

        now_utc = datetime.now(timezone.utc)
        to_date = now_utc.strftime("%Y-%m-%d")
        from_date = (now_utc - timedelta(days=max(lookback_days, 1))).strftime("%Y-%m-%d")

        url = (
            f"https://api.upstox.com/v3/historical-candle/{encoded}/minutes/"
            f"{timeframe_minutes}/{to_date}/{from_date}"
        )
        headers = {
            "Authorization": f"Bearer {self.access_token}",
            "Accept": "application/json",
        }

        try:
            resp = self.session.get(url, headers=headers, timeout=self.timeout)
            if resp.status_code == 200:
                raw_candles = resp.json().get("data", {}).get("candles", [])
                # Upstox returns candles newest first [timestamp, o, h, l, c, v, oi]
                # Sort ascending (oldest first) for charting and technical analysis
                parsed: list[dict[str, Any]] = []
                for bar in reversed(raw_candles):
                    if len(bar) >= 5:
                        parsed.append(
                            {
                                "timestamp": bar[0],
                                "open": float(bar[1]),
                                "high": float(bar[2]),
                                "low": float(bar[3]),
                                "close": float(bar[4]),
                                "volume": int(bar[5]) if len(bar) > 5 else 0,
                            }
                        )
                if parsed:
                    self._candle_cache[symbol] = parsed
                    return parsed
        except Exception:
            pass

        return self._candle_cache.get(symbol, [])

