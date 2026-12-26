"""Unified indicator engine.

This module orchestrates the independently tested indicator families.

Reference:
    ROADMAP_STOCK-BOT.pdf — Phase 4, Indicator Engine.
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Final
from uuid import uuid4
import pandas as pd

from market.indicators.momentum import add_momentum_indicators
from market.indicators.structure import add_structure_indicators
from market.indicators.trend import add_trend_indicators
from market.indicators.volatility import add_volatility_indicators
from market.indicators.volume import add_volume_indicators
from monitoring.receipts import ReceiptWriter


class IndicatorEngine:
    """Calculate the complete Phase 4 indicator set.

    The engine is intentionally limited to feature calculation.
    It does not generate trading signals or make execution decisions.
    """

    def __init__(
        self,
        *,
        trend_sma_period: int = 20,
        rsi_period: int = 14,
        roc_period: int = 14,
        atr_period: int = 14,
        bollinger_period: int = 20,
        bollinger_std: float = 2.0,
        realized_volatility_period: int = 20,
        rvol_period: int = 20,
        volume_change_period: int = 1,
        structure_period: int = 20,
        annualization_factor: float | None = None,
    ) -> None:
        """Configure indicator parameters."""
        self.trend_sma_period = trend_sma_period
        self.rsi_period = rsi_period
        self.roc_period = roc_period

        self.atr_period = atr_period
        self.bollinger_period = bollinger_period
        self.bollinger_std = bollinger_std
        self.realized_volatility_period = (
            realized_volatility_period
        )
        self.annualization_factor = annualization_factor

        self.rvol_period = rvol_period
        self.volume_change_period = volume_change_period

        self.structure_period = structure_period

    @staticmethod
    def _validate_input(data: pd.DataFrame) -> None:
        """Validate the minimum candle schema."""
        if not isinstance(data, pd.DataFrame):
            raise TypeError(
                "data must be a pandas DataFrame"
            )

        required = {
            "open",
            "high",
            "low",
            "close",
            "volume",
        }

        missing = required.difference(data.columns)

        if missing:
            raise ValueError(
                f"missing required OHLCV columns: "
                f"{sorted(missing)}"
            )

        if data.empty:
            raise ValueError(
                "data must not be empty"
            )

    def calculate(
        self,
        data: pd.DataFrame,
        *,
        emit_receipt: bool = True,
    ) -> pd.DataFrame:
        """Calculate all configured indicators.

        Returns:
            A new DataFrame containing the original OHLCV data
            plus all Phase 4 indicator columns.

        The input DataFrame is never mutated.
        """
        self._validate_input(data)
        run_id = f"FEAT-{uuid4().hex[:10]}"
        writer = ReceiptWriter() if emit_receipt else None
        if writer is not None:
            writer.start(
                "feature_building",
                run_id,
                trigger="indicator_engine",
                expected_every=900.0,
                stage="calculate_indicators",
                reason=f"Computing indicators for {len(data)} bars",
            )

        if "symbol" in data.columns and data["symbol"].astype(str).str.upper().nunique() > 1:
            parts = []
            for _, grp in data.groupby(data["symbol"].astype(str).str.upper(), sort=False, observed=True):
                parts.append(self._calculate_single(grp.copy()))
            result = pd.concat(parts, axis=0).reindex(data.index)
        else:
            result = self._calculate_single(data.copy())

        if writer is not None:
            last_ts = None
            if "timestamp" in result.columns and not result.empty:
                last_ts = str(result["timestamp"].iloc[-1])
            writer.finish(
                "feature_building",
                run_id,
                state="SUCCEEDED",
                stage="completed",
                progress=1.0,
                reason=f"Computed {len(result.columns)} columns on {len(result)} bars",
                outputs={
                    "counters": {"rows": len(result), "columns": len(result.columns)},
                    "last_bar_timestamp": last_ts,
                },
            )
        return result

    def _calculate_single(self, result: pd.DataFrame) -> pd.DataFrame:
        # ---------------------------------------------------------
        # Trend
        # ---------------------------------------------------------
        result = add_trend_indicators(
            result,
            sma_period=self.trend_sma_period,
        )

        # ---------------------------------------------------------
        # Momentum
        # ---------------------------------------------------------
        result = add_momentum_indicators(
            result,
            rsi_period=self.rsi_period,
            roc_period=self.roc_period,
        )

        # ---------------------------------------------------------
        # Volatility
        # ---------------------------------------------------------
        result = add_volatility_indicators(
            result,
            atr_period=self.atr_period,
            bollinger_period=self.bollinger_period,
            bollinger_std=self.bollinger_std,
            realized_volatility_period=(
                self.realized_volatility_period
            ),
            annualization_factor=self.annualization_factor,
        )

        # ---------------------------------------------------------
        # Volume
        # ---------------------------------------------------------
        result = add_volume_indicators(
            result,
            rvol_period=self.rvol_period,
            volume_change_period=(
                self.volume_change_period
            ),
        )

        # ---------------------------------------------------------
        # Price structure
        # ---------------------------------------------------------
        result = add_structure_indicators(
            result,
            period=self.structure_period,
        )
        return result


def calculate_indicators(
    data: pd.DataFrame,
    **kwargs: object,
) -> pd.DataFrame:
    """Convenience function for one-shot indicator calculation."""
    engine = IndicatorEngine(**kwargs)
    return engine.calculate(data)


DECISION_WARMUP_TOLERANCE: Final[float] = 1e-6
FULL_CONVERGENCE_WARMUP_TOLERANCE: Final[float] = 1e-9
BARS_PER_5M_SESSION_IST: Final[int] = 75
MIN_BOOTSTRAP_SESSIONS_5M: Final[int] = 4
RECOMMENDED_BOOTSTRAP_SESSIONS_5M: Final[int] = 7


@dataclass(frozen=True, slots=True)
class WarmupSpec:
    """Warm-up requirement specification for a single registered indicator column."""

    feature: str
    category: str  # "recursive" | "rolling" | "session_reset" | "prior_session"
    min_valid_bars: int
    bars_1e_6: int
    bars_1e_9: int
    decay_alpha: float | None = None


_WARMUP_SPECS: Final[dict[str, WarmupSpec]] = {
    # Recursive (IIR / exponential) features — empirical upper envelope across NSE 5m & synthetic series
    "ema_9": WarmupSpec("ema_9", "recursive", 9, 45, 80, decay_alpha=2.0 / 10.0),
    "ema_20": WarmupSpec("ema_20", "recursive", 20, 100, 180, decay_alpha=2.0 / 21.0),
    "ema_50": WarmupSpec("ema_50", "recursive", 50, 240, 450, decay_alpha=2.0 / 51.0),
    "rsi_14": WarmupSpec("rsi_14", "recursive", 15, 225, 315, decay_alpha=1.0 / 14.0),
    "macd": WarmupSpec("macd", "recursive", 26, 230, 320, decay_alpha=2.0 / 27.0),
    "macd_signal": WarmupSpec("macd_signal", "recursive", 34, 230, 320, decay_alpha=2.0 / 27.0),
    "macd_histogram": WarmupSpec("macd_histogram", "recursive", 34, 230, 320, decay_alpha=2.0 / 27.0),
    "atr_14": WarmupSpec("atr_14", "recursive", 14, 190, 300, decay_alpha=1.0 / 14.0),
    # Finite rolling-window features (zero IIR tail past min_valid_bars)
    "sma": WarmupSpec("sma", "rolling", 20, 20, 20),
    "bb_middle": WarmupSpec("bb_middle", "rolling", 20, 20, 20),
    "bb_upper": WarmupSpec("bb_upper", "rolling", 20, 20, 20),
    "bb_lower": WarmupSpec("bb_lower", "rolling", 20, 20, 20),
    "bb_width": WarmupSpec("bb_width", "rolling", 20, 20, 20),
    "realized_volatility_20": WarmupSpec("realized_volatility_20", "rolling", 21, 21, 21),
    "roc_14": WarmupSpec("roc_14", "rolling", 15, 15, 15),
    "rvol_20": WarmupSpec("rvol_20", "rolling", 21, 21, 21),
    "volume_change_1": WarmupSpec("volume_change_1", "rolling", 2, 2, 2),
    "higher_high": WarmupSpec("higher_high", "rolling", 2, 2, 2),
    "higher_low": WarmupSpec("higher_low", "rolling", 2, 2, 2),
    "lower_high": WarmupSpec("lower_high", "rolling", 2, 2, 2),
    "lower_low": WarmupSpec("lower_low", "rolling", 2, 2, 2),
    "swing_high": WarmupSpec("swing_high", "rolling", 5, 5, 5),
    "swing_low": WarmupSpec("swing_low", "rolling", 5, 5, 5),
    "support_20": WarmupSpec("support_20", "rolling", 21, 21, 21),
    "resistance_20": WarmupSpec("resistance_20", "rolling", 21, 21, 21),
    "distance_to_support_pct": WarmupSpec("distance_to_support_pct", "rolling", 21, 21, 21),
    "distance_to_resistance_pct": WarmupSpec("distance_to_resistance_pct", "rolling", 21, 21, 21),
    "retest_up": WarmupSpec("retest_up", "rolling", 21, 21, 21),
    "retest_down": WarmupSpec("retest_down", "rolling", 21, 21, 21),
    "retest_level": WarmupSpec("retest_level", "rolling", 21, 21, 21),
    "retest_distance_pct": WarmupSpec("retest_distance_pct", "rolling", 21, 21, 21),
    # Intraday session-reset features (must begin at 09:15 IST of the active session)
    "vwap": WarmupSpec("vwap", "session_reset", 75, 75, 75),
    "vwap_distance_pct": WarmupSpec("vwap_distance_pct", "session_reset", 75, 75, 75),
    "opening_range_high": WarmupSpec("opening_range_high", "session_reset", 75, 75, 75),
    "opening_range_low": WarmupSpec("opening_range_low", "session_reset", 75, 75, 75),
    "opening_range_width": WarmupSpec("opening_range_width", "session_reset", 75, 75, 75),
    # Prior-session reference features (must span full prior IST session + current IST session)
    "previous_day_high": WarmupSpec("previous_day_high", "prior_session", 150, 150, 150),
    "previous_day_low": WarmupSpec("previous_day_low", "prior_session", 150, 150, 150),
}

FEATURE_WARMUP_REQUIREMENTS: Final[dict[str, WarmupSpec]] = dict(_WARMUP_SPECS)


def warmup_bars_required(feature: str, tol: float = DECISION_WARMUP_TOLERANCE) -> int:
    """Return the minimum 5-minute warm-up bar count required for ``feature`` to converge within ``tol``.

    Guarantees:
    - Monotonic with respect to ``tol`` (tighter tolerances return >= bars).
    - Exact handling of finite rolling, session-reset (75 bars/day), prior-session (150 bars),
      and recursive IIR/Wilder features calibrated on empirical convergence measurements.

    Does not guarantee:
    - Dynamic runtime adjustment when non-default indicator periods are passed to ``IndicatorEngine``.
    """
    if not isinstance(tol, (int, float)) or math.isnan(float(tol)) or float(tol) <= 0.0:
        raise ValueError(f"tol must be a positive finite float, got {tol!r}")

    key = str(feature).strip()
    spec = _WARMUP_SPECS.get(key)
    if spec is None:
        raise ValueError(f"Unknown registered indicator feature: {feature!r}")

    tol_f = float(tol)
    if spec.category != "recursive" or spec.decay_alpha is None:
        return spec.min_valid_bars

    if tol_f >= DECISION_WARMUP_TOLERANCE:
        # Scale smoothly downwards only between DECISION (1e-6) and min_valid_bars for looser tol,
        # returning exact spec.bars_1e_6 at tol == 1e-6.
        if tol_f <= DECISION_WARMUP_TOLERANCE * 1.0000001:
            return spec.bars_1e_6
        extra = math.ceil(math.log(DECISION_WARMUP_TOLERANCE / tol_f) / math.log(1.0 - spec.decay_alpha))
        return max(spec.min_valid_bars, spec.bars_1e_6 + extra)

    if tol_f >= FULL_CONVERGENCE_WARMUP_TOLERANCE:
        return spec.bars_1e_9

    # Tighter than 1e-9: extrapolate using exponential IIR decay factor (1 - alpha)^k.
    extra = math.ceil(math.log(tol_f / FULL_CONVERGENCE_WARMUP_TOLERANCE) / math.log(1.0 - spec.decay_alpha))
    return max(spec.bars_1e_9, spec.bars_1e_9 + extra)
