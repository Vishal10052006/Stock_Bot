"""Causal Upstox V3 historical-candle provider for live paper startup.

The provider uses the same Upstox access token as the realtime feed and
returns only candles strictly before a requested decision timestamp for seed
history. Live candles still come exclusively from the realtime feed.
"""

from __future__ import annotations

from datetime import timedelta
import os
from pathlib import Path
import time
from urllib.parse import quote
import requests

import pandas as pd

from core.environment import load_environment
from market.candles.models import Candle
from market.data.ingestion.providers.upstox.diagnostics import (
    ConnectivityDiagnostic,
    ConnectivityErrorCategory,
    classify_connectivity_error,
    redact_secrets,
)


class UpstoxHistoryError(RuntimeError):
    """Raised when Upstox historical data cannot be retrieved or decoded."""

    def __init__(
        self,
        message: str,
        *,
        category: str | None = None,
        status_code: int | None = None,
        is_transient: bool = False,
        is_external_infrastructure: bool = False,
        operational_guidance: str | None = None,
        diagnostic: ConnectivityDiagnostic | None = None,
    ) -> None:
        super().__init__(message)
        self.category = category or (diagnostic.category.value if diagnostic else None)
        self.status_code = status_code or (diagnostic.status_code if diagnostic else None)
        self.is_transient = is_transient or (diagnostic.is_transient if diagnostic else False)
        self.is_external_infrastructure = (
            is_external_infrastructure or (diagnostic.is_external_infrastructure if diagnostic else False)
        )
        self.operational_guidance = operational_guidance or (diagnostic.actionable_guidance if diagnostic else None)
        self.diagnostic = diagnostic


class UpstoxHistoryProvider:
    """Fetch causal 5-minute history from Upstox Historical Candle V3."""

    def __init__(
        self,
        *,
        access_token: str,
        instrument_mapper,
        lookback_days: int = 10,
        interval_minutes: int = 5,
        max_retries: int = 3,
        retry_delay_seconds: float = 0.5,
        request_timeout_seconds: float = 15.0,
    ) -> None:
        if not access_token.strip():
            raise ValueError("access_token must not be empty")
        if lookback_days <= 0:
            raise ValueError("lookback_days must be positive")
        if interval_minutes <= 0 or interval_minutes > 300:
            raise ValueError("interval_minutes must be in [1, 300]")
        if max_retries <= 0:
            raise ValueError("max_retries must be positive")
        if retry_delay_seconds < 0:
            raise ValueError("retry_delay_seconds must not be negative")
        if request_timeout_seconds <= 0:
            raise ValueError("request_timeout_seconds must be positive")
        self.access_token = access_token.strip()
        self.instrument_mapper = instrument_mapper
        self.lookback_days = lookback_days
        self.interval_minutes = interval_minutes
        self.max_retries = max_retries
        self.retry_delay_seconds = retry_delay_seconds
        self.request_timeout_seconds = request_timeout_seconds

    @classmethod
    def from_env(
        cls,
        instrument_mapper,
        *,
        env_var: str = "UPSTOX_ACCESS_TOKEN",
        env_file: Path | str | None = None,
        max_retries: int = 3,
        retry_delay_seconds: float = 0.5,
    ) -> "UpstoxHistoryProvider":
        """Create a history provider from the existing Upstox credentials."""
        if env_file is not None:
            load_environment(env_file, override=True)
        token = os.getenv(env_var, "").strip()
        if not token:
            raise ValueError(f"{env_var} is required for Upstox historical data")
        return cls(
            access_token=token,
            instrument_mapper=instrument_mapper,
            lookback_days=int(os.getenv("UPSTOX_HISTORY_LOOKBACK_DAYS", "10")),
            max_retries=max_retries,
            retry_delay_seconds=retry_delay_seconds,
        )

    def _request_candles(self, url: str) -> list[list]:
        """Fetch raw candles with bounded retries for transient failures only."""
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "Authorization": f"Bearer {self.access_token}",
        }
        for attempt in range(self.max_retries):
            try:
                response = requests.get(
                    url,
                    headers=headers,
                    timeout=self.request_timeout_seconds,
                )
            except (requests.exceptions.ConnectionError, requests.exceptions.Timeout) as exc:
                if attempt + 1 >= self.max_retries:
                    diag = classify_connectivity_error(exc)
                    raise UpstoxHistoryError(
                        f"Upstox historical request failed after {self.max_retries} attempts: {type(exc).__name__} ({diag.summary}). Guidance: {diag.actionable_guidance}",
                        diagnostic=diag,
                    ) from exc
                if self.retry_delay_seconds > 0:
                    time.sleep(self.retry_delay_seconds * (2 ** attempt))
                continue
            except requests.RequestException as exc:
                diag = classify_connectivity_error(exc)
                raise UpstoxHistoryError(
                    f"Upstox historical request failed: {type(exc).__name__} ({diag.summary}). Guidance: {diag.actionable_guidance}",
                    diagnostic=diag,
                ) from exc

            # Non-retryable authentication / permission errors
            if response.status_code in {401, 403}:
                diag = classify_connectivity_error("Authentication failed", status_code=response.status_code)
                raise UpstoxHistoryError(
                    f"Upstox authentication failed with HTTP {response.status_code}. "
                    f"Check that UPSTOX_ACCESS_TOKEN is valid and not expired. Guidance: {diag.actionable_guidance}",
                    diagnostic=diag,
                )

            # Transient HTTP errors (429 Rate Limit, 5xx Server Error)
            if response.status_code == 429 or response.status_code >= 500:
                if attempt + 1 >= self.max_retries:
                    diag = classify_connectivity_error(f"HTTP {response.status_code}", status_code=response.status_code)
                    raise UpstoxHistoryError(
                        f"Upstox historical request failed with HTTP {response.status_code} "
                        f"after {self.max_retries} attempts. Guidance: {diag.actionable_guidance}",
                        diagnostic=diag,
                    )
                if self.retry_delay_seconds > 0:
                    time.sleep(self.retry_delay_seconds * (2 ** attempt))
                continue

            if not response.ok:
                diag = classify_connectivity_error(f"HTTP {response.status_code}", status_code=response.status_code)
                raise UpstoxHistoryError(
                    f"Upstox historical request failed with HTTP {response.status_code}. Guidance: {diag.actionable_guidance}",
                    diagnostic=diag,
                )

            try:
                body = response.json()
            except Exception as exc:
                diag = classify_connectivity_error(exc)
                raise UpstoxHistoryError(
                    f"Upstox historical response was not valid JSON. Guidance: {diag.actionable_guidance}",
                    diagnostic=diag,
                ) from exc

            if body.get("status") != "success":
                raise UpstoxHistoryError(
                    "Upstox historical candle request was unsuccessful"
                )
            return body.get("data", {}).get("candles", [])

        raise UpstoxHistoryError(
            f"Upstox historical request failed after {self.max_retries} attempts"
        )

    def _fetch(self, instrument_key: str, cutoff: pd.Timestamp) -> list[list]:
        """Fetch raw V3 candles for one instrument."""
        local = cutoff.tz_convert("Asia/Kolkata")
        to_date = local.date().isoformat()
        from_date = (local.date() - timedelta(days=self.lookback_days)).isoformat()
        encoded_key = quote(instrument_key, safe="")
        url = (
            "https://api.upstox.com/v3/historical-candle/"
            f"{encoded_key}/minutes/{self.interval_minutes}/{to_date}/{from_date}"
        )
        return self._request_candles(url)

    def frame(
        self,
        symbol: str,
        cutoff: pd.Timestamp,
        *,
        include_cutoff: bool = False,
    ) -> pd.DataFrame:
        """Return causal OHLCV history with an optional inclusive cutoff."""
        timestamp = pd.Timestamp(cutoff)
        if timestamp.tzinfo is None:
            raise ValueError("cutoff must be timezone-aware")

        normalized = symbol.strip().upper()
        instrument_key = self.instrument_mapper.instrument_key(normalized)
        candles = self._fetch(instrument_key, timestamp)

        rows = []
        for raw in candles:
            if len(raw) < 6:
                continue
            rows.append(
                {
                    "timestamp": pd.Timestamp(raw[0]),
                    "symbol": normalized,
                    "open": float(raw[1]),
                    "high": float(raw[2]),
                    "low": float(raw[3]),
                    "close": float(raw[4]),
                    "volume": float(raw[5]),
                }
            )

        frame = pd.DataFrame(
            rows,
            columns=[
                "timestamp",
                "symbol",
                "open",
                "high",
                "low",
                "close",
                "volume",
            ],
        )
        if frame.empty:
            return frame

        frame["timestamp"] = pd.to_datetime(
            frame["timestamp"],
            utc=True,
            errors="raise",
        )
        if include_cutoff:
            frame = frame.loc[frame["timestamp"] <= timestamp].copy()
        else:
            frame = frame.loc[frame["timestamp"] < timestamp].copy()
        frame = frame.sort_values("timestamp", kind="stable")
        frame = frame.drop_duplicates(["timestamp", "symbol"], keep="last")
        return frame.reset_index(drop=True)

    def _fetch_intraday(self, instrument_key: str) -> list[list]:
        """Fetch raw current-trading-day candles from Upstox Intraday V3."""
        encoded_key = quote(instrument_key, safe="")
        url = (
            "https://api.upstox.com/v3/historical-candle/intraday/"
            f"{encoded_key}/minutes/{self.interval_minutes}"
        )
        return self._request_candles(url)

    @staticmethod
    def _frame_from_raw(symbol: str, candles: list[list]) -> pd.DataFrame:
        """Normalize raw Upstox candles into the canonical OHLCV frame."""
        rows = []
        for raw in candles:
            if len(raw) < 6:
                continue
            rows.append(
                {
                    "timestamp": pd.Timestamp(raw[0]),
                    "symbol": symbol,
                    "open": float(raw[1]),
                    "high": float(raw[2]),
                    "low": float(raw[3]),
                    "close": float(raw[4]),
                    "volume": float(raw[5]),
                }
            )

        frame = pd.DataFrame(
            rows,
            columns=[
                "timestamp",
                "symbol",
                "open",
                "high",
                "low",
                "close",
                "volume",
            ],
        )
        if frame.empty:
            return frame

        frame["timestamp"] = pd.to_datetime(
            frame["timestamp"],
            utc=True,
            errors="raise",
        )
        frame = frame.sort_values("timestamp", kind="stable")
        frame = frame.drop_duplicates(["timestamp", "symbol"], keep="last")
        return frame.reset_index(drop=True)

    def intraday_frame(
        self,
        symbol: str,
        *,
        target_timestamp: pd.Timestamp | None = None,
        max_retries: int = 3,
        retry_delay: float = 0.5,
    ) -> pd.DataFrame:
        """Return current-day candles, retrying until an optional target appears."""
        if max_retries <= 0:
            raise ValueError("max_retries must be positive")
        if retry_delay < 0:
            raise ValueError("retry_delay must not be negative")

        normalized = symbol.strip().upper()
        instrument_key = self.instrument_mapper.instrument_key(normalized)

        target_utc = None
        if target_timestamp is not None:
            target = pd.Timestamp(target_timestamp)
            if target.tzinfo is None:
                raise ValueError("target_timestamp must be timezone-aware")
            target_utc = target.tz_convert("UTC")

        attempts = max_retries if target_utc is not None else 1
        frame = pd.DataFrame()

        for attempt in range(attempts):
            frame = self._frame_from_raw(
                normalized,
                self._fetch_intraday(instrument_key),
            )
            if target_utc is None:
                break
            if not frame.empty and (frame["timestamp"] == target_utc).any():
                break
            if attempt + 1 < attempts and retry_delay:
                time.sleep(retry_delay)

        if target_utc is not None and not frame.empty:
            frame = frame.loc[frame["timestamp"] <= target_utc].copy()
            frame = frame.reset_index(drop=True)

        return frame

    def candles(self, symbol: str, cutoff: pd.Timestamp) -> tuple[Candle, ...]:
        """Return causal Candle objects for canonical history seeding."""
        frame = self.frame(symbol, cutoff)
        return tuple(
            Candle(
                symbol=row.symbol,
                exchange="NSE",
                timeframe_minutes=self.interval_minutes,
                timestamp=row.timestamp,
                open=float(row.open),
                high=float(row.high),
                low=float(row.low),
                close=float(row.close),
                volume=float(row.volume),
            )
            for row in frame.itertuples(index=False)
        )


__all__ = ["UpstoxHistoryError", "UpstoxHistoryProvider"]
