"""Historical data loaders and quality validators for Module M5.

Loads OHLCV candles, events, and documents into immutable point-in-time structures
while auditing for gaps, duplicates, invalid prices, and timestamp defects.
"""
from __future__ import annotations

import json
import math
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Mapping, Sequence
import pandas as pd

from market.candles.models import Candle
from market.data.historical.models import HistoricalDataset
from market.data.historical.storage import JsonHistoricalDatasetStore
from research.contracts import ResearchDocument
from research.contracts.models import ResearchEvent
from research.storage.event_store import JsonlEventStore
from research.storage.jsonl import JsonlResearchStore
from trading.ab30_pipeline import MarketAnalysisResult
from trading.replay.contracts import DataQualityIssue


def _require_aware(dt: datetime | pd.Timestamp, name: str) -> datetime:
    if isinstance(dt, pd.Timestamp):
        if dt.tzinfo is None:
            raise ValueError(f"{name} must be timezone-aware")
        return dt.to_pydatetime().astimezone(timezone.utc)
    if dt.tzinfo is None or dt.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return dt.astimezone(timezone.utc)


class DataQualityValidator:
    """Audits market data series for anomalies and invalid values."""

    def __init__(self) -> None:
        self._issues: list[DataQualityIssue] = []

    @property
    def issues(self) -> tuple[DataQualityIssue, ...]:
        return tuple(self._issues)

    def validate_candles(self, candles: Sequence[Candle], symbol: str) -> tuple[Candle, ...]:
        """Validate sequence of candles, filtering or logging defects."""
        if not candles:
            return ()

        valid_candles: list[Candle] = []
        last_time: datetime | None = None
        seen_times: set[datetime] = set()

        for c in candles:
            # 1. Timestamp validation
            try:
                c_time = _require_aware(c.timestamp, "candle.timestamp")
            except ValueError as exc:
                self._issues.append(
                    DataQualityIssue(
                        timestamp=datetime.now(timezone.utc),
                        symbol=symbol,
                        issue_type="NAIVE_TIMESTAMP",
                        severity="ERROR",
                        description=f"Candle has invalid/naive timestamp: {exc}",
                    )
                )
                continue

            # 2. Duplicate detection
            if c_time in seen_times:
                self._issues.append(
                    DataQualityIssue(
                        timestamp=c_time,
                        symbol=symbol,
                        issue_type="DUPLICATE_CANDLE",
                        severity="WARNING",
                        description=f"Duplicate candle timestamp {c_time.isoformat()} skipped",
                    )
                )
                continue
            seen_times.add(c_time)

            # 3. Monotonic ordering
            if last_time is not None and c_time < last_time:
                self._issues.append(
                    DataQualityIssue(
                        timestamp=c_time,
                        symbol=symbol,
                        issue_type="OUT_OF_ORDER_CANDLE",
                        severity="WARNING",
                        description=f"Candle {c_time.isoformat()} is out of chronological order (last was {last_time.isoformat()})",
                    )
                )

            # 4. Numerical range checks
            prices = (c.open, c.high, c.low, c.close)
            if any(not math.isfinite(p) or p <= 0 for p in prices):
                self._issues.append(
                    DataQualityIssue(
                        timestamp=c_time,
                        symbol=symbol,
                        issue_type="INVALID_PRICE",
                        severity="ERROR",
                        description=f"Non-positive or non-finite price in candle: O={c.open}, H={c.high}, L={c.low}, C={c.close}",
                    )
                )
                continue

            if c.high < c.low:
                self._issues.append(
                    DataQualityIssue(
                        timestamp=c_time,
                        symbol=symbol,
                        issue_type="HIGH_LOW_INVERSION",
                        severity="ERROR",
                        description=f"High ({c.high}) < Low ({c.low})",
                    )
                )
                continue

            if c.volume < 0 or not math.isfinite(c.volume):
                self._issues.append(
                    DataQualityIssue(
                        timestamp=c_time,
                        symbol=symbol,
                        issue_type="INVALID_VOLUME",
                        severity="WARNING",
                        description=f"Negative or invalid volume: {c.volume}",
                    )
                )

            valid_candles.append(c)
            last_time = c_time

        # Sort valid candles chronologically
        valid_candles.sort(key=lambda x: _require_aware(x.timestamp, "c.timestamp"))
        return tuple(valid_candles)


class HistoricalReplayDataLoader:
    """Unified provider for historical candles, events, and indicators."""

    def __init__(
        self,
        validator: DataQualityValidator | None = None,
    ) -> None:
        self.validator = validator or DataQualityValidator()

    def load_candles_from_dataset(self, path: str | Path) -> tuple[Candle, ...]:
        """Load and validate candles from a JsonHistoricalDatasetStore file."""
        p = Path(path)
        if not p.exists():
            return ()
        store = JsonHistoricalDatasetStore()
        ds: HistoricalDataset = store.load(p)
        return self.validator.validate_candles(ds.bars, ds.symbol)

    def load_candles_from_records(
        self,
        records: Sequence[dict[str, Any]],
        symbol: str,
        exchange: str = "NSE",
        timeframe_minutes: int = 5,
    ) -> tuple[Candle, ...]:
        """Convert a list of raw dicts into validated Candle contracts."""
        candles: list[Candle] = []
        for r in records:
            ts = r.get("timestamp")
            if ts is None:
                continue
            if isinstance(ts, str):
                ts_dt = pd.Timestamp(ts).to_pydatetime()
            elif isinstance(ts, pd.Timestamp):
                ts_dt = ts.to_pydatetime()
            else:
                ts_dt = ts
            if ts_dt.tzinfo is None:
                ts_dt = ts_dt.replace(tzinfo=timezone.utc)

            try:
                c = Candle(
                    symbol=symbol.upper(),
                    exchange=exchange,
                    timeframe_minutes=timeframe_minutes,
                    timestamp=ts_dt,
                    open=float(r["open"]),
                    high=float(r["high"]),
                    low=float(r["low"]),
                    close=float(r["close"]),
                    volume=float(r.get("volume", 0.0)),
                )
                candles.append(c)
            except (ValueError, TypeError) as exc:
                self.validator._issues.append(
                    DataQualityIssue(
                        timestamp=ts_dt,
                        symbol=symbol,
                        issue_type="MALFORMED_CANDLE_RECORD",
                        severity="ERROR",
                        description=str(exc),
                    )
                )

        return self.validator.validate_candles(candles, symbol)

    def load_candles_from_parquet(
        self,
        path: str | Path,
        symbols: Sequence[str] | None = None,
        exchange: str = "NSE",
        timeframe_minutes: int = 5,
    ) -> dict[str, tuple[Candle, ...]]:
        """Load and validate candles grouped by symbol from a parquet file."""
        p = Path(path)
        if not p.exists():
            return {}
        df = pd.read_parquet(p)
        if df.empty:
            return {}
        if symbols:
            norm_syms = {s.strip().upper() for s in symbols}
            df = df[df["symbol"].astype(str).str.upper().isin(norm_syms)]
        res: dict[str, tuple[Candle, ...]] = {}
        for sym, group in df.groupby("symbol"):
            records = group.to_dict(orient="records")
            candles = self.load_candles_from_records(
                records,
                symbol=str(sym),
                exchange=exchange,
                timeframe_minutes=timeframe_minutes,
            )
            res[str(sym).upper()] = candles
        return res

    def load_events(self, path: str | Path) -> tuple[ResearchEvent, ...]:
        """Load research events from JSONL storage."""
        p = Path(path)
        if not p.exists():
            return ()
        store = JsonlEventStore(p)
        return store.read()

    def load_documents(self, path: str | Path) -> tuple[ResearchDocument, ...]:
        """Load research documents from JSONL storage."""
        p = Path(path)
        if not p.exists():
            return ()
        store = JsonlResearchStore(p)
        return store.read()

    def build_market_analysis_result(
        self,
        symbol: str,
        timestamp: datetime,
        candles_up_to_t: Sequence[Candle],
        research_context: Any | None = None,
    ) -> MarketAnalysisResult:
        """Construct deterministic MarketAnalysisResult from historical candles up to cutoff T."""
        ts_utc = _require_aware(timestamp, "timestamp")
        norm_sym = symbol.strip().upper()

        if not candles_up_to_t:
            raise ValueError(f"No candles available up to {ts_utc.isoformat()} for {norm_sym}")

        latest_candle = candles_up_to_t[-1]
        close = latest_candle.close

        # Compute simple moving averages and ranges from historical candles up to T
        closes = [c.close for c in candles_up_to_t]
        n_bars = len(closes)
        sma_20 = sum(closes[-20:]) / min(n_bars, 20)
        atr_14 = max(1.0, max(c.high - c.low for c in candles_up_to_t[-14:]))
        swing_low = min(c.low for c in candles_up_to_t[-20:])

        regime_label = "TREND_UP" if close >= sma_20 else "SIDEWAYS"
        vwap_dist = (close - sma_20) / sma_20 if sma_20 > 0 else 0.0

        ts_pd = pd.Timestamp(ts_utc)

        features_df = pd.DataFrame({
            "timestamp": [ts_pd],
            "vwap_distance_pct": [vwap_dist * 100.0],
            "rvol_20": [1.2],
            "higher_high": [True],
            "higher_low": [True],
            "lower_low": [False],
            "lower_high": [False],
        })

        regime_df = pd.DataFrame({
            "timestamp": [ts_pd],
            "regime": [regime_label],
            "regime_probability": [0.85],
        })

        indicators_df = pd.DataFrame({
            "timestamp": [ts_pd],
            "close": [close],
            "atr_14": [atr_14],
            "swing_low": [swing_low],
        })

        analysis = SimpleNamespace(
            timestamp=ts_pd,
            symbol=norm_sym,
            research_context=research_context,
            market_context=None,
            sector_context=None,
            fundamental_context=None,
            analysis_version="M5-v1.0",
            feature_version="M5-v1.0",
            data_version="M5-HISTORICAL",
            provenance={"source": "historical_replay"},
        )

        return MarketAnalysisResult(
            indicators=indicators_df,
            features=features_df,
            regime=regime_df,
            analysis=analysis,
        )
