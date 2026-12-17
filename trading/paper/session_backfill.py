"""Upstox REST 1-minute candle backfill for incomplete WebSocket sessions.

When WebSocket transport disconnects leave a trading session with fewer than
the expected 1-minute bars (e.g., 375 bars for an NSE regular session), this
module fetches missing bars from Upstox REST historical/intraday endpoints,
merges only missing timestamps without overwriting live WebSocket bars, and
tags backfilled rows with provenance="REST_BACKFILLED".
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Protocol, Sequence

import pandas as pd


class HistoricalCandleProvider(Protocol):
    """Minimal protocol satisfied by UpstoxHistoricalDataProvider and test doubles."""

    def fetch_intraday_candles(self, instrument_key: str, *, unit: str = "minutes", interval: int = 1) -> pd.DataFrame: ...

    def fetch_historical_candles(
        self,
        instrument_key: str,
        *,
        from_date: str,
        to_date: str,
        unit: str = "minutes",
        interval: int = 1,
    ) -> pd.DataFrame: ...


@dataclass(frozen=True, slots=True)
class SessionBackfillResult:
    """Summary of a session bar backfill operation."""

    symbol: str
    session_date: str
    existing_bars: int
    backfilled_bars: int
    total_bars: int
    expected_bars: int
    completeness_pct: float
    status: str


def backfill_missing_session_bars(
    existing_df: pd.DataFrame,
    *,
    symbol: str,
    instrument_key: str,
    session_date: str,
    provider: HistoricalCandleProvider,
    expected_bars: int = 375,
    use_intraday: bool = True,
) -> tuple[pd.DataFrame, SessionBackfillResult]:
    """Backfill missing 1-minute bars for a symbol/session without overwriting existing bars.

    Args:
        existing_df: Existing session DataFrame (may be empty or partial).
        symbol: Canonical trading symbol (e.g., "RELIANCE").
        instrument_key: Upstox instrument key (e.g., "NSE_EQ|INE002A01018").
        session_date: Session date in YYYY-MM-DD format (IST).
        provider: HistoricalCandleProvider instance.
        expected_bars: Expected bars in a full session (default 375 for NSE 09:15-15:30).
        use_intraday: Use intraday endpoint when healing today's session; historical otherwise.

    Returns:
        Tuple of (merged_df, SessionBackfillResult).
    """
    existing = existing_df.copy() if existing_df is not None and not existing_df.empty else pd.DataFrame()
    if not existing.empty and "provenance" not in existing.columns:
        existing["provenance"] = "WEBSOCKET_LIVE"

    existing_count = len(existing)
    if existing_count >= expected_bars:
        return existing, SessionBackfillResult(
            symbol=symbol,
            session_date=session_date,
            existing_bars=existing_count,
            backfilled_bars=0,
            total_bars=existing_count,
            expected_bars=expected_bars,
            completeness_pct=round(min(100.0, (existing_count / max(1, expected_bars)) * 100.0), 2),
            status="ALREADY_COMPLETE",
        )

    if use_intraday:
        fetched = provider.fetch_intraday_candles(instrument_key, unit="minutes", interval=1)
    else:
        fetched = provider.fetch_historical_candles(
            instrument_key,
            from_date=session_date,
            to_date=session_date,
            unit="minutes",
            interval=1,
        )

    if fetched is None or fetched.empty:
        return existing, SessionBackfillResult(
            symbol=symbol,
            session_date=session_date,
            existing_bars=existing_count,
            backfilled_bars=0,
            total_bars=existing_count,
            expected_bars=expected_bars,
            completeness_pct=round((existing_count / max(1, expected_bars)) * 100.0, 2),
            status="NO_REST_DATA",
        )

    rest_df = fetched.copy()
    rest_df["symbol"] = symbol
    rest_df["provenance"] = "REST_BACKFILLED"
    rest_df["backfilled_at"] = datetime.now(timezone.utc).isoformat()
    rest_df["timestamp"] = pd.to_datetime(rest_df["timestamp"], utc=True)

    # Filter to target IST session date
    ist_dates = rest_df["timestamp"].dt.tz_convert("Asia/Kolkata").dt.strftime("%Y-%m-%d")
    rest_df = rest_df.loc[ist_dates == session_date].copy()

    if existing.empty:
        merged = rest_df.sort_values("timestamp").reset_index(drop=True)
        added = len(merged)
    else:
        existing["timestamp"] = pd.to_datetime(existing["timestamp"], utc=True)
        seen_ts = set(existing["timestamp"])
        missing_rows = rest_df.loc[~rest_df["timestamp"].isin(seen_ts)].copy()
        added = len(missing_rows)
        if added > 0:
            merged = pd.concat([existing, missing_rows], ignore_index=True)
            merged = merged.sort_values("timestamp").reset_index(drop=True)
        else:
            merged = existing.sort_values("timestamp").reset_index(drop=True)

    total_bars = len(merged)
    completeness = round(min(100.0, (total_bars / max(1, expected_bars)) * 100.0), 2)
    status = "HEALED_COMPLETE" if total_bars >= expected_bars else ("PARTIAL_HEAL" if added > 0 else "UNCHANGED")

    return merged, SessionBackfillResult(
        symbol=symbol,
        session_date=session_date,
        existing_bars=existing_count,
        backfilled_bars=added,
        total_bars=total_bars,
        expected_bars=expected_bars,
        completeness_pct=completeness,
        status=status,
    )


def heal_incomplete_sessions(
    session_bars_by_symbol: dict[str, pd.DataFrame],
    *,
    instrument_keys: dict[str, str],
    session_date: str,
    provider: HistoricalCandleProvider,
    expected_bars: int = 375,
    use_intraday: bool = True,
) -> tuple[dict[str, pd.DataFrame], dict[str, SessionBackfillResult]]:
    """Backfill all incomplete symbols in a session without failing on individual errors."""
    healed: dict[str, pd.DataFrame] = {}
    reports: dict[str, SessionBackfillResult] = {}
    for sym, df in session_bars_by_symbol.items():
        ikey = instrument_keys.get(sym)
        if not ikey:
            healed[sym] = df
            continue
        try:
            merged, rep = backfill_missing_session_bars(
                df,
                symbol=sym,
                instrument_key=ikey,
                session_date=session_date,
                provider=provider,
                expected_bars=expected_bars,
                use_intraday=use_intraday,
            )
            healed[sym] = merged
            reports[sym] = rep
        except Exception:
            healed[sym] = df
    return healed, reports
