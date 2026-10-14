"""M20.2 — Live Upstox market-data ingestion and real-time candle pipeline."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
import json
import os
import sys
from time import monotonic
from typing import Any, Mapping
from urllib.parse import quote
from zoneinfo import ZoneInfo
import requests

from market.candles.aggregator import CandleAggregator
from market.candles.models import Candle
from market.data.events import MarketEvent, MarketEventType
from market.data.historical.nse_calendar import NSETradingCalendar
from market.data.validation import MarketEventValidator
from .hardening import (
    CircuitBreaker,
    CircuitOpenError,
    CircuitState,
    SecretRedactor,
    validate_market_payload,
)

IST = ZoneInfo("Asia/Kolkata")

DEFAULT_INSTRUMENT_MAP = {
    "ITC": "NSE_EQ|INE154A01025",
    "RELIANCE": "NSE_EQ|INE002A01018",
    "TCS": "NSE_EQ|INE467B01029",
    "EICHERMOT": "NSE_EQ|INE066A01021",
    "HDFCBANK": "NSE_EQ|INE040A01034",
}


@dataclass(frozen=True, slots=True)
class MarketSessionState:
    """Current market session state derived from the authoritative exchange calendar."""

    is_trading_day: bool
    is_open: bool
    session_status: str
    local_time: datetime
    session_date: date


class MaahiMarketFeed:
    """Real-time Upstox market-data boundary for Maahi with session calendar awareness."""

    def __init__(
        self,
        *,
        access_token: str | None = None,
        instrument_map: Mapping[str, str] | None = None,
        session: requests.Session | None = None,
        timeout: float = 4.0,
        calendar: NSETradingCalendar | None = None,
        aggregator: CandleAggregator | None = None,
        aggregator_1m: CandleAggregator | None = None,
        event_validator: MarketEventValidator | None = None,
        circuit_breaker: CircuitBreaker | None = None,
    ) -> None:
        if access_token is None:
            self.access_token = os.getenv("UPSTOX_ACCESS_TOKEN", "").strip()
        else:
            self.access_token = access_token.strip()

        self.instrument_map = dict(instrument_map or DEFAULT_INSTRUMENT_MAP)
        self.session = session or requests.Session()
        self.timeout = timeout
        self.calendar = calendar or NSETradingCalendar()
        self.aggregator = aggregator or CandleAggregator(timeframe_minutes=5)
        self.aggregator_1m = aggregator_1m or CandleAggregator(timeframe_minutes=1)
        self.event_validator = event_validator or MarketEventValidator(
            max_event_age_seconds=15.0,
            max_future_skew_seconds=2.0,
        )
        self._candle_cache: dict[str, list[dict[str, Any]]] = {}
        self._candle_query_cache: dict[tuple[str, int, int], tuple[float, list[dict[str, Any]]]] = {}

        # Hardened reliability and secret protection
        self.redactor = SecretRedactor([self.access_token] if self.access_token else None)
        self.circuit_breaker = circuit_breaker or CircuitBreaker(
            name="upstox_market_feed",
            failure_threshold=3,
            recovery_timeout_seconds=15.0,
        )

        # Observable provider health & failure telemetry
        self.healthy: bool = bool(self.access_token)
        self.last_error: str | None = None
        self.consecutive_failures: int = 0
        self.last_success_time: datetime | None = None
        self.last_ingestion_time: datetime | None = None

    def is_configured(self) -> bool:
        return bool(self.access_token)

    def get_session_state(self, dt: datetime | None = None) -> MarketSessionState:
        """Derive the market session state using the authoritative NSE trading calendar."""
        local_dt = (dt or datetime.now(timezone.utc)).astimezone(IST)
        session_date = local_dt.date()

        is_trading_day = self.calendar.is_trading_day(session_date)
        session = self.calendar.get_session(session_date) if is_trading_day else None

        if not is_trading_day:
            status = "MARKET_CLOSED_WEEKEND" if session_date.weekday() >= 5 else "MARKET_CLOSED_HOLIDAY"
            return MarketSessionState(
                is_trading_day=False,
                is_open=False,
                session_status=status,
                local_time=local_dt,
                session_date=session_date,
            )

        if session is None:
            return MarketSessionState(
                is_trading_day=True,
                is_open=False,
                session_status="MARKET_SESSION_UNAVAILABLE",
                local_time=local_dt,
                session_date=session_date,
            )

        current_time = local_dt.time()
        if current_time < session.open_time:
            status = "PRE_MARKET"
            is_open = False
        elif current_time >= session.close_time:
            status = "POST_MARKET_CLOSED"
            is_open = False
        else:
            status = "LIVE_MARKET_OPEN"
            is_open = True

        return MarketSessionState(
            is_trading_day=True,
            is_open=is_open,
            session_status=status,
            local_time=local_dt,
            session_date=session_date,
        )

    def health_report(self) -> dict[str, Any]:
        """Return provider health status for observability."""
        return {
            "configured": self.is_configured(),
            "healthy": self.healthy,
            "last_error": self.last_error,
            "consecutive_failures": self.consecutive_failures,
            "last_success_time": self.last_success_time.isoformat() if self.last_success_time else None,
            "last_ingestion_time": self.last_ingestion_time.isoformat() if self.last_ingestion_time else None,
            "circuit_state": self.circuit_breaker.state.value,
        }

    def fetch_quotes(self, symbols: list[str] | None = None) -> dict[str, float]:
        """Fetch real-time LTP quotes for requested symbols."""
        if not self.access_token:
            self.healthy = False
            return {}

        if self.circuit_breaker.state == CircuitState.OPEN:
            self.healthy = False
            self.last_error = f"Circuit breaker OPEN: {self.circuit_breaker.last_failure_reason}"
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

        def _fetch():
            resp = self.session.get(
                "https://api.upstox.com/v3/market-quote/quotes",
                headers=headers,
                params=params,
                timeout=self.timeout,
            )
            if resp.status_code != 200:
                raise RuntimeError(f"Upstox HTTP {resp.status_code}")
            return resp

        try:
            resp = self.circuit_breaker.call(_fetch)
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
                        ltp_val = float(ltp)
                        validate_market_payload({"last_price": ltp_val})
                        result[sym] = ltp_val
                    except (ValueError, TypeError, Exception):
                        pass

            self.healthy = True
            self.last_error = None
            self.consecutive_failures = 0
            self.last_success_time = datetime.now(timezone.utc)
            return result
        except Exception as exc:
            self.healthy = False
            self.last_error = self.redactor.redact_text(str(exc))
            self.consecutive_failures += 1
            return {}

    def fetch_candles(
        self,
        symbol: str,
        *,
        timeframe_minutes: int = 5,
        lookback_days: int = 2,
    ) -> list[dict[str, Any]]:
        """Fetch real chronological OHLCV candles directly from Upstox V3 with provenance."""
        if not self.access_token or symbol not in self.instrument_map:
            self.healthy = False
            return self._candle_cache.get(symbol, [])

        cache_key = (symbol, timeframe_minutes, lookback_days)
        # Refresh forming intraday candles frequently while the NSE session is open.
        # During closed sessions, keep the longer cache to avoid needless provider calls.
        now_utc = datetime.now(timezone.utc)
        session_state = self.get_session_state(now_utc)
        cache_ttl_seconds = 10.0 if session_state.is_open else 60.0
        cached_query = self._candle_query_cache.get(cache_key)
        if cached_query and monotonic() - cached_query[0] < cache_ttl_seconds:
            return list(cached_query[1])

        if self.circuit_breaker.state == CircuitState.OPEN:
            self.healthy = False
            self.last_error = f"Circuit breaker OPEN: {self.circuit_breaker.last_failure_reason}"
            return self._candle_cache.get(symbol, [])

        instrument_key = self.instrument_map[symbol]
        encoded = quote(instrument_key, safe="")

        now_ist = now_utc.astimezone(IST)

        # Build valid from_date and to_date (never future, from_date <= to_date)
        to_date_d = now_ist.date()
        from_date_d = to_date_d - timedelta(days=max(lookback_days, 1))
        if from_date_d > to_date_d:
            from_date_d = to_date_d

        to_date = to_date_d.isoformat()
        from_date = from_date_d.isoformat()

        url = (
            f"https://api.upstox.com/v3/historical-candle/{encoded}/minutes/"
            f"{timeframe_minutes}/{to_date}/{from_date}"
        )
        headers = {
            "Authorization": f"Bearer {self.access_token}",
            "Accept": "application/json",
        }

        def _fetch_candles_req():
            resp = self.session.get(url, headers=headers, timeout=self.timeout)
            if resp.status_code == 400:
                # Permanent client request error: do not crash or trip circuit breaker with retries
                return resp
            if resp.status_code != 200:
                raise RuntimeError(f"Upstox candle HTTP {resp.status_code}")
            return resp

        try:
            resp = self.circuit_breaker.call(_fetch_candles_req)
            if resp.status_code != 200:
                self.healthy = False
                self.last_error = f"Upstox candle HTTP {resp.status_code} for {symbol}"
                return self._candle_cache.get(symbol, [])

            raw_candles = resp.json().get("data", {}).get("candles", [])
            intraday_url = (
                f"https://api.upstox.com/v3/historical-candle/intraday/"
                f"{encoded}/minutes/{timeframe_minutes}"
            )
            try:
                intraday_resp = self.session.get(
                    intraday_url, headers=headers, timeout=self.timeout
                )
                if intraday_resp.status_code == 200:
                    intraday_candles = (
                        intraday_resp.json()
                        .get("data", {})
                        .get("candles", [])
                    )
                    if intraday_candles:
                        existing_ts = {str(b[0]) for b in raw_candles if b}
                        new_intra = [b for b in intraday_candles if str(b[0]) not in existing_ts]
                        raw_candles = new_intra + raw_candles
            except Exception:
                pass
            ingestion_time_iso = now_utc.isoformat()

            parsed: list[dict[str, Any]] = []
            for bar in reversed(raw_candles):
                if len(bar) >= 5:
                    bar_time_str = str(bar[0])
                    # Validate candle prices
                    try:
                        o_val, h_val, l_val, c_val = float(bar[1]), float(bar[2]), float(bar[3]), float(bar[4])
                        validate_market_payload({"open": o_val, "high": h_val, "low": l_val, "close": c_val})
                    except Exception:
                        continue

                    # Parse start time and compute bucket end time
                    try:
                        # Upstox returns ISO timestamps like "2026-10-09T15:25:00+05:30"
                        bar_dt = datetime.fromisoformat(bar_time_str)
                        if bar_dt.tzinfo is None:
                            bar_dt = bar_dt.replace(tzinfo=IST)
                        end_dt = bar_dt + timedelta(minutes=timeframe_minutes)
                        start_iso = bar_dt.isoformat()
                        end_iso = end_dt.isoformat()
                        age_sec = (now_utc - bar_dt.astimezone(timezone.utc)).total_seconds()
                        bar_is_today = (bar_dt.astimezone(IST).date() == session_state.session_date)
                    except Exception:
                        start_iso = bar_time_str
                        end_iso = bar_time_str
                        age_sec = 0.0
                        bar_is_today = False

                    # Provenance determination: only live if session is open, bar date matches session date, and bar is fresh
                    if session_state.is_open and bar_is_today and age_sec <= (timeframe_minutes * 60 + 60):
                        provenance = "UPSTOX_LIVE_SESSION"
                    else:
                        provenance = "UPSTOX_HISTORICAL_SESSION"

                    parsed.append(
                        {
                            "timestamp": bar_time_str,
                            "open": o_val,
                            "high": h_val,
                            "low": l_val,
                            "close": c_val,
                            "volume": int(bar[5]) if len(bar) > 5 else 0,
                            "start_time": start_iso,
                            "end_time": end_iso,
                            "ingestion_time": ingestion_time_iso,
                            "source_event_time": start_iso,
                            "provenance": provenance,
                        }
                    )

            if parsed:
                self._candle_cache[symbol] = parsed
                self._candle_query_cache[cache_key] = (monotonic(), parsed)
                self.healthy = True
                self.last_error = None
                self.consecutive_failures = 0
                self.last_success_time = now_utc
                self.last_ingestion_time = now_utc
                return parsed

        except Exception as exc:
            self.healthy = False
            self.last_error = self.redactor.redact_text(str(exc))
            self.consecutive_failures += 1

        return self._candle_cache.get(symbol, [])

    def process_event(self, event: MarketEvent) -> dict[str, Candle | None]:
        """Validate and route a canonical MarketEvent to 1m and 5m candle aggregators.

        Returns a mapping {"1m": completed_1m_candle, "5m": completed_5m_candle}.
        Duplicate or out-of-order events are safely filtered by the event validator.
        """
        validation = self.event_validator.validate(event)
        if not validation.valid:
            return {"1m": None, "5m": None}

        completed_5m = self.aggregator.update(event)
        completed_1m = self.aggregator_1m.update(event)
        self.last_ingestion_time = datetime.now(timezone.utc)
        return {"1m": completed_1m, "5m": completed_5m}

    def process_quote_tick(
        self,
        symbol: str,
        price: float,
        volume: float = 0.0,
        exchange_timestamp: datetime | None = None,
    ) -> Candle | None:
        """Feed a live trade tick to CandleAggregators during open market sessions.

        Returns completed 5-minute candle if the tick completed a 5m bucket, else None.
        Also updates the 1-minute candle aggregator concurrently.
        """
        ts = exchange_timestamp or datetime.now(timezone.utc)
        normalized_symbol = symbol.strip().upper()
        event = MarketEvent(
            event_id=f"{normalized_symbol}:{ts.isoformat()}:{price}:{volume}",
            symbol=normalized_symbol,
            exchange="NSE",
            event_type=MarketEventType.TRADE,
            price=price,
            volume=volume,
            exchange_timestamp=ts,
            received_timestamp=datetime.now(timezone.utc),
        )
        res = self.process_event(event)
        return res["5m"]

    def get_forming_candle(self, symbol: str, *, timeframe_minutes: int = 5) -> Candle | None:
        """Return the current in-progress candle for symbol without popping aggregator state."""
        if timeframe_minutes == 1:
            return self.aggregator_1m.current_candle(symbol)
        return self.aggregator.current_candle(symbol)

    def get_forming_candle_1m(self, symbol: str) -> Candle | None:
        """Convenience accessor for current in-progress 1-minute candle."""
        return self.aggregator_1m.current_candle(symbol)

    def get_forming_candle_5m(self, symbol: str) -> Candle | None:
        """Convenience accessor for current in-progress 5-minute candle."""
        return self.aggregator.current_candle(symbol)

