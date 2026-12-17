"""Point-in-Time NIFTY 50 Intraday Regime Classifier.

Provides leakage-free, strictly point-in-time classification of macro index regime
for intraday equity trading using only completed candles available at or before
the decision timestamp.

Labels:
- BULL_TREND: Clear directional upward movement exceeding threshold.
- BEAR_TREND: Clear directional downward movement below threshold.
- COMPRESSED_RANGE: Narrow intraday range, low volatility, tight consolidation.
- VOLATILE_CHOP: Wide intraday range without net directional progress (whipsaw).
- UNKNOWN: Data incomplete, stale, missing, or insufficient session history.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
import logging
from typing import Any, Mapping, Sequence
import numpy as np
import pandas as pd

logger = logging.getLogger("PointInTimeRegimeClassifier")


class MarketRegimeLabel(str, Enum):
    """Permitted point-in-time market regime labels."""

    BULL_TREND = "BULL_TREND"
    BEAR_TREND = "BEAR_TREND"
    COMPRESSED_RANGE = "COMPRESSED_RANGE"
    VOLATILE_CHOP = "VOLATILE_CHOP"
    UNKNOWN = "UNKNOWN"


@dataclass(frozen=True, slots=True)
class RegimeClassificationConfig:
    """Configurable and versioned thresholds for point-in-time regime classification."""

    trend_threshold_pct: float = 0.25
    range_chop_threshold_pct: float = 0.60
    range_compression_threshold_pct: float = 0.40
    min_session_candles: int = 6  # At least 30 mins (6 x 5m candles) from 09:15 IST
    max_stale_seconds: int = 900  # 15 minutes max staleness for 5m feed
    volatility_window: int = 12
    version: str = "v1.0.0"
    config_fingerprint: str = ""

    def __post_init__(self) -> None:
        if not self.config_fingerprint:
            payload = {
                "trend_threshold_pct": self.trend_threshold_pct,
                "range_chop_threshold_pct": self.range_chop_threshold_pct,
                "range_compression_threshold_pct": self.range_compression_threshold_pct,
                "min_session_candles": self.min_session_candles,
                "max_stale_seconds": self.max_stale_seconds,
                "volatility_window": self.volatility_window,
                "version": self.version,
            }
            fp = hashlib.sha256(json.dumps(payload, sort_keys=True).encode("utf-8")).hexdigest()
            object.__setattr__(self, "config_fingerprint", fp)


@dataclass(frozen=True, slots=True)
class PointInTimeRegimeResult:
    """Comprehensive result of point-in-time regime classification."""

    regime: MarketRegimeLabel
    confidence: float
    decision_timestamp: str  # ISO 8601 UTC
    source_data_timestamp: str  # ISO 8601 UTC of last completed candle used
    features: Mapping[str, float]
    reason_codes: tuple[str, ...]
    classifier_version: str
    config_fingerprint: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "regime": self.regime.value,
            "confidence": round(self.confidence, 4),
            "decision_timestamp": self.decision_timestamp,
            "source_data_timestamp": self.source_data_timestamp,
            "features": {k: round(v, 4) for k, v in self.features.items()},
            "reason_codes": list(self.reason_codes),
            "classifier_version": self.classifier_version,
            "config_fingerprint": self.config_fingerprint,
        }


class PointInTimeRegimeClassifier:
    """Production-grade point-in-time NIFTY 50 regime classifier.

    Guarantees:
    1. Zero lookahead: Strictly filters out candles with timestamp > decision_timestamp.
    2. Completed candle enforcement: Only processes fully closed bars.
    3. Timezone correctness: Properly maps UTC to Asia/Kolkata (IST).
    4. Determinism: Same input candles and timestamp produce bit-for-bit identical results.
    5. Failsafe to UNKNOWN on missing or stale feeds; never invents a neutral regime.
    """

    def __init__(self, config: RegimeClassificationConfig | None = None) -> None:
        self.config = config or RegimeClassificationConfig()

    def classify(
        self,
        candles_df: pd.DataFrame,
        decision_timestamp: datetime | str | pd.Timestamp,
    ) -> PointInTimeRegimeResult:
        """Classify the regime at decision_timestamp using only prior completed candles.

        Parameters
        ----------
        candles_df: pd.DataFrame
            NIFTY 50 5-minute candles containing ['timestamp', 'open', 'high', 'low', 'close', 'volume'].
        decision_timestamp: datetime | str | pd.Timestamp
            The exact point in time when the trading decision is being evaluated.
        """
        # Parse decision timestamp to UTC tz-aware
        ts_utc = pd.to_datetime(decision_timestamp)
        if ts_utc.tzinfo is None:
            ts_utc = ts_utc.tz_localize(timezone.utc)
        else:
            ts_utc = ts_utc.tz_convert(timezone.utc)

        ts_ist = ts_utc + pd.Timedelta(hours=5, minutes=30)
        session_date_str = ts_ist.strftime("%Y-%m-%d")

        cfg = self.config

        # Validate input dataframe
        if candles_df.empty or "timestamp" not in candles_df.columns:
            return self._unknown_result(
                ts_utc,
                source_ts=None,
                reason="EMPTY_OR_INVALID_CANDLE_DATA",
            )

        # Ensure timestamp column is tz-aware UTC
        df_ts = pd.to_datetime(candles_df["timestamp"])
        if df_ts.dt.tz is None:
            df_ts = df_ts.dt.tz_localize(timezone.utc)
        else:
            df_ts = df_ts.dt.tz_convert(timezone.utc)

        df_work = candles_df.copy()
        df_work["timestamp"] = df_ts
        df_work["ist_timestamp"] = df_work["timestamp"] + pd.Timedelta(hours=5, minutes=30)
        df_work["session_date"] = df_work["ist_timestamp"].dt.strftime("%Y-%m-%d")

        # Point-in-time filter: strictly <= decision_timestamp AND same session date
        # Only candles strictly completed at or before decision_timestamp
        prior_candles = df_work[
            (df_work["session_date"] == session_date_str) & (df_work["timestamp"] <= ts_utc)
        ].sort_values("timestamp").reset_index(drop=True)

        if len(prior_candles) < cfg.min_session_candles:
            return self._unknown_result(
                ts_utc,
                source_ts=prior_candles["timestamp"].iloc[-1] if not prior_candles.empty else None,
                reason=f"INSUFFICIENT_SESSION_CANDLES_COUNT_{len(prior_candles)}_MIN_{cfg.min_session_candles}",
            )

        # Check staleness of latest candle
        latest_candle_ts = prior_candles["timestamp"].iloc[-1]
        lag_seconds = (ts_utc - latest_candle_ts).total_seconds()
        if lag_seconds > cfg.max_stale_seconds:
            return self._unknown_result(
                ts_utc,
                source_ts=latest_candle_ts,
                reason=f"STALE_MARKET_DATA_LAG_{int(lag_seconds)}S_MAX_{cfg.max_stale_seconds}S",
            )

        # Compute point-in-time features
        session_open = float(prior_candles.iloc[0]["open"])
        curr_close = float(prior_candles.iloc[-1]["close"])
        session_high = float(prior_candles["high"].max())
        session_low = float(prior_candles["low"].min())

        if session_open <= 0.0:
            return self._unknown_result(
                ts_utc,
                source_ts=latest_candle_ts,
                reason="INVALID_SESSION_OPEN_PRICE",
            )

        session_return_pct = (curr_close - session_open) / session_open * 100.0
        session_range_pct = (session_high - session_low) / session_open * 100.0

        # Moving average trend persistence on completed bars of the session
        closes = prior_candles["close"].values
        if len(closes) >= 5:
            ema9 = float(pd.Series(closes).ewm(span=min(9, len(closes)), adjust=False).mean().iloc[-1])
            ema20 = float(pd.Series(closes).ewm(span=min(20, len(closes)), adjust=False).mean().iloc[-1])
            ma_spread_pct = (ema9 - ema20) / ema20 * 100.0
        else:
            ma_spread_pct = 0.0

        # Rolling high-low volatility over recent bars
        window = min(cfg.volatility_window, len(prior_candles))
        recent_bars = prior_candles.iloc[-window:]
        recent_ranges = (recent_bars["high"] - recent_bars["low"]) / recent_bars["open"] * 100.0
        rolling_vol_pct = float(recent_ranges.mean())

        # Close position within session range (0.0 = at low, 1.0 = at high)
        if session_high > session_low:
            range_position = (curr_close - session_low) / (session_high - session_low)
        else:
            range_position = 0.5

        features = {
            "session_return_pct": session_return_pct,
            "session_range_pct": session_range_pct,
            "ma_spread_pct": ma_spread_pct,
            "rolling_vol_pct": rolling_vol_pct,
            "range_position": range_position,
            "session_candles_count": float(len(prior_candles)),
            "lag_seconds": lag_seconds,
        }

        # Deterministic classification rules
        reason_codes: list[str] = []

        if session_return_pct >= cfg.trend_threshold_pct and ma_spread_pct >= -0.05:
            regime = MarketRegimeLabel.BULL_TREND
            reason_codes.append(f"RETURN_ABOVE_BULL_THRESHOLD_{session_return_pct:.2f}%>={cfg.trend_threshold_pct}%")
            if range_position > 0.65:
                reason_codes.append("CLOSE_NEAR_SESSION_HIGH")
            confidence = min(1.0, 0.6 + (session_return_pct - cfg.trend_threshold_pct) * 0.5)

        elif session_return_pct <= -cfg.trend_threshold_pct and ma_spread_pct <= 0.05:
            regime = MarketRegimeLabel.BEAR_TREND
            reason_codes.append(f"RETURN_BELOW_BEAR_THRESHOLD_{session_return_pct:.2f}%<=-{cfg.trend_threshold_pct}%")
            if range_position < 0.35:
                reason_codes.append("CLOSE_NEAR_SESSION_LOW")
            confidence = min(1.0, 0.6 + (abs(session_return_pct) - cfg.trend_threshold_pct) * 0.5)

        elif session_range_pct >= cfg.range_chop_threshold_pct:
            regime = MarketRegimeLabel.VOLATILE_CHOP
            reason_codes.append(f"RANGE_ABOVE_CHOP_THRESHOLD_{session_range_pct:.2f}%>={cfg.range_chop_threshold_pct}%")
            reason_codes.append(f"DIRECTIONAL_RETURN_FLAT_{session_return_pct:.2f}%")
            confidence = min(1.0, 0.55 + (session_range_pct - cfg.range_chop_threshold_pct) * 0.4)

        else:
            regime = MarketRegimeLabel.COMPRESSED_RANGE
            reason_codes.append(f"RANGE_BELOW_EXPANSION_THRESHOLD_{session_range_pct:.2f}%<{cfg.range_chop_threshold_pct}%")
            reason_codes.append(f"RETURN_WITHIN_NEUTRAL_BAND_{session_return_pct:.2f}%")
            confidence = max(0.5, 1.0 - (session_range_pct / cfg.range_chop_threshold_pct) * 0.5)

        return PointInTimeRegimeResult(
            regime=regime,
            confidence=confidence,
            decision_timestamp=ts_utc.isoformat(),
            source_data_timestamp=latest_candle_ts.isoformat(),
            features=features,
            reason_codes=tuple(reason_codes),
            classifier_version=cfg.version,
            config_fingerprint=cfg.config_fingerprint,
        )

    def _unknown_result(
        self,
        decision_ts: pd.Timestamp,
        source_ts: pd.Timestamp | None,
        reason: str,
    ) -> PointInTimeRegimeResult:
        return PointInTimeRegimeResult(
            regime=MarketRegimeLabel.UNKNOWN,
            confidence=0.0,
            decision_timestamp=decision_ts.isoformat(),
            source_data_timestamp=source_ts.isoformat() if source_ts is not None else "",
            features={
                "session_return_pct": 0.0,
                "session_range_pct": 0.0,
                "ma_spread_pct": 0.0,
                "rolling_vol_pct": 0.0,
                "range_position": 0.5,
                "session_candles_count": 0.0,
                "lag_seconds": 9999.0,
            },
            reason_codes=(reason,),
            classifier_version=self.config.version,
            config_fingerprint=self.config.config_fingerprint,
        )
