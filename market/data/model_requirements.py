"""Centralized typed registry for model-specific historical data requirements.

Every model, indicator, strategy, and analytical engine in STOCK_BOT explicitly declares
its historical lookback requirements, warm-up needs, prediction horizons, and data completeness
thresholds.

Reference:
    STOCK_BOT Multi-Timeframe Architecture — Phase 3 & Phase 4.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Mapping, Sequence


class ModelReadinessStatus(str, Enum):
    """Explicit quantitative model data readiness classifications."""

    READY = "READY"
    INSUFFICIENT_HISTORY = "INSUFFICIENT_HISTORY"
    WARMUP_INCOMPLETE = "WARMUP_INCOMPLETE"
    DATA_STALE = "DATA_STALE"
    DATA_GAP_DETECTED = "DATA_GAP_DETECTED"
    PROVIDER_UNAVAILABLE = "PROVIDER_UNAVAILABLE"
    INVALID_DATA = "INVALID_DATA"


def normalize_data_source(source: str | None) -> str:
    """Normalize data source identifier across providers, transports, and formats."""
    if not source:
        return "UPSTOX_REFERENCE_DATA"
    src_clean = str(source).strip()
    upper_src = src_clean.upper().replace(" ", "_").replace("-", "_")
    if "UPSTOX" in upper_src:
        if "LIVE" in upper_src or "FEED" in upper_src or "V3" in upper_src:
            return "UPSTOX_LIVE_FEED"
        if "HISTORICAL" in upper_src or "SESSION" in upper_src:
            return "UPSTOX_HISTORICAL_SESSION"
        if "DELAYED" in upper_src:
            return "UPSTOX_DELAYED_FEED"
        return "UPSTOX_REFERENCE_DATA"
    if "1M" in upper_src:
        return "AGGREGATED_FROM_1M"
    if "5M" in upper_src:
        return "AGGREGATED_FROM_5M"
    if "SCANNER" in upper_src:
        return "SCANNER_OBSERVATION"
    if "CACHE" in upper_src:
        return "OBSERVATION_CACHE"
    return upper_src


@dataclass(frozen=True, slots=True)
class ModelDataRequirements:
    """Typed contract defining one model or engine's historical data requirements."""

    model_id: str
    model_version: str
    engine_name: str
    required_timeframes: tuple[str, ...]
    minimum_history_bars: int
    warmup_bars: int
    preferred_history_bars: int
    maximum_history_bars: int
    required_features: tuple[str, ...]
    prediction_horizon: str
    minimum_data_completeness: float = 0.95
    permitted_data_sources: tuple[str, ...] = (
        "UPSTOX_LIVE_FEED",
        "UPSTOX_HISTORICAL_SESSION",
        "UPSTOX_REFERENCE_DATA",
        "UPSTOX_DELAYED_FEED",
        "UPSTOX_V3",
        "Upstox V3",
        "UPSTOX",
        "AGGREGATED_FROM_1M",
        "AGGREGATED_FROM_5M",
        "SCANNER_OBSERVATION",
        "OBSERVATION_CACHE",
    )
    dependency_reason: str = ""

    def __post_init__(self) -> None:
        if not self.model_id.strip():
            raise ValueError("model_id must not be empty")
        if not self.model_version.strip():
            raise ValueError("model_version must not be empty")
        if not self.required_timeframes:
            raise ValueError("required_timeframes must contain at least one timeframe")
        if self.minimum_history_bars <= 0:
            raise ValueError("minimum_history_bars must be positive")
        if self.warmup_bars < 0:
            raise ValueError("warmup_bars cannot be negative")
        if self.preferred_history_bars < self.minimum_history_bars:
            raise ValueError("preferred_history_bars must be >= minimum_history_bars")
        if self.maximum_history_bars < self.preferred_history_bars:
            raise ValueError("maximum_history_bars must be >= preferred_history_bars")
        if not (0.0 <= self.minimum_data_completeness <= 1.0):
            raise ValueError("minimum_data_completeness must be between 0.0 and 1.0")

    def as_dict(self) -> dict[str, Any]:
        return {
            "model_id": self.model_id,
            "model_version": self.model_version,
            "engine_name": self.engine_name,
            "required_timeframes": list(self.required_timeframes),
            "minimum_history_bars": self.minimum_history_bars,
            "warmup_bars": self.warmup_bars,
            "preferred_history_bars": self.preferred_history_bars,
            "maximum_history_bars": self.maximum_history_bars,
            "required_features": list(self.required_features),
            "prediction_horizon": self.prediction_horizon,
            "minimum_data_completeness": self.minimum_data_completeness,
            "permitted_data_sources": list(self.permitted_data_sources),
            "dependency_reason": self.dependency_reason,
        }


@dataclass(frozen=True, slots=True)
class ModelReadinessResult:
    """Evaluated readiness outcome for a specific model given actual historical data."""

    model_id: str
    status: ModelReadinessStatus
    timeframe: str
    available_bars: int
    required_bars: int
    warmup_bars: int
    data_completeness: float
    latest_timestamp: str | None = None
    data_source: str = "UNKNOWN"
    is_ready: bool = False
    details: Mapping[str, Any] = field(default_factory=dict)
    message: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "model_id": self.model_id,
            "status": self.status.value,
            "timeframe": self.timeframe,
            "available_bars": self.available_bars,
            "required_bars": self.required_bars,
            "warmup_bars": self.warmup_bars,
            "data_completeness": round(self.data_completeness, 4),
            "latest_timestamp": self.latest_timestamp,
            "data_source": self.data_source,
            "is_ready": self.is_ready,
            "message": self.message,
            "details": dict(self.details),
        }


class ModelDataRequirementsRegistry:
    """Centralized registry governing data lookback, warm-up, and readiness validation."""

    def __init__(self) -> None:
        self._registry: dict[str, ModelDataRequirements] = {}
        self._register_canonical_models()

    def register(self, requirements: ModelDataRequirements) -> None:
        """Register or update a model's data requirements contract."""
        if not isinstance(requirements, ModelDataRequirements):
            raise TypeError("requirements must be an instance of ModelDataRequirements")
        self._registry[requirements.model_id] = requirements

    def get(self, model_id: str) -> ModelDataRequirements | None:
        """Retrieve requirements for a model by its identifier."""
        return self._registry.get(model_id)

    def list_all(self) -> list[ModelDataRequirements]:
        """Return all registered model requirement contracts."""
        return list(self._registry.values())

    def validate_readiness(
        self,
        model_id: str,
        *,
        available_bars: int,
        timeframe: str = "5m",
        data_source: str = "UPSTOX_REFERENCE_DATA",
        data_age_seconds: float | None = None,
        max_staleness_seconds: float = 900.0,
        missing_bar_count: int = 0,
        latest_timestamp: str | None = None,
        is_provider_healthy: bool = True,
    ) -> ModelReadinessResult:
        """Evaluate whether historical data fulfills a model's requirements fail-closed."""
        req = self._registry.get(model_id)
        if req is None:
            return ModelReadinessResult(
                model_id=model_id,
                status=ModelReadinessStatus.INVALID_DATA,
                timeframe=timeframe,
                available_bars=available_bars,
                required_bars=0,
                warmup_bars=0,
                data_completeness=0.0,
                latest_timestamp=latest_timestamp,
                data_source=data_source,
                is_ready=False,
                message=f"Model '{model_id}' is not registered in data requirements registry",
            )

        # 1. Provider health check
        if not is_provider_healthy:
            return ModelReadinessResult(
                model_id=model_id,
                status=ModelReadinessStatus.PROVIDER_UNAVAILABLE,
                timeframe=timeframe,
                available_bars=available_bars,
                required_bars=req.minimum_history_bars,
                warmup_bars=req.warmup_bars,
                data_completeness=0.0,
                latest_timestamp=latest_timestamp,
                data_source=data_source,
                is_ready=False,
                message="Underlying market data provider or feed is disconnected / unhealthy",
            )

        # 2. Timeframe support check
        if timeframe not in req.required_timeframes:
            return ModelReadinessResult(
                model_id=model_id,
                status=ModelReadinessStatus.INVALID_DATA,
                timeframe=timeframe,
                available_bars=available_bars,
                required_bars=req.minimum_history_bars,
                warmup_bars=req.warmup_bars,
                data_completeness=0.0,
                latest_timestamp=latest_timestamp,
                data_source=data_source,
                is_ready=False,
                message=f"Timeframe '{timeframe}' unsupported by model (requires {req.required_timeframes})",
            )

        # 3. Permitted data source check
        norm_source = normalize_data_source(data_source)
        is_permitted = False
        if not req.permitted_data_sources:
            is_permitted = True
        else:
            for p_src in req.permitted_data_sources:
                if (
                    data_source == p_src
                    or norm_source == p_src
                    or normalize_data_source(p_src) == norm_source
                    or ("UPSTOX" in norm_source and "UPSTOX" in p_src.upper())
                ):
                    is_permitted = True
                    break

        if not is_permitted:
            return ModelReadinessResult(
                model_id=model_id,
                status=ModelReadinessStatus.INVALID_DATA,
                timeframe=timeframe,
                available_bars=available_bars,
                required_bars=req.minimum_history_bars,
                warmup_bars=req.warmup_bars,
                data_completeness=0.0,
                latest_timestamp=latest_timestamp,
                data_source=data_source,
                is_ready=False,
                message=f"Data source '{data_source}' not permitted for model '{model_id}'",
            )

        # 4. Minimum history threshold (fail closed)
        if available_bars < req.minimum_history_bars:
            return ModelReadinessResult(
                model_id=model_id,
                status=ModelReadinessStatus.INSUFFICIENT_HISTORY,
                timeframe=timeframe,
                available_bars=available_bars,
                required_bars=req.minimum_history_bars,
                warmup_bars=req.warmup_bars,
                data_completeness=round(available_bars / req.minimum_history_bars, 4) if req.minimum_history_bars > 0 else 0.0,
                latest_timestamp=latest_timestamp,
                data_source=data_source,
                is_ready=False,
                message=f"Insufficient history: {available_bars} bars available < {req.minimum_history_bars} required",
            )

        # 5. Warm-up threshold check
        effective_warmup = max(req.minimum_history_bars, req.warmup_bars)
        if available_bars < effective_warmup:
            return ModelReadinessResult(
                model_id=model_id,
                status=ModelReadinessStatus.WARMUP_INCOMPLETE,
                timeframe=timeframe,
                available_bars=available_bars,
                required_bars=req.minimum_history_bars,
                warmup_bars=req.warmup_bars,
                data_completeness=round(available_bars / effective_warmup, 4),
                latest_timestamp=latest_timestamp,
                data_source=data_source,
                is_ready=False,
                message=f"Warm-up incomplete: {available_bars} bars < {effective_warmup} warm-up bars required",
            )

        # 6. Data completeness / gap detection
        total_expected = available_bars + missing_bar_count
        completeness = available_bars / total_expected if total_expected > 0 else 1.0
        if completeness < req.minimum_data_completeness:
            return ModelReadinessResult(
                model_id=model_id,
                status=ModelReadinessStatus.DATA_GAP_DETECTED,
                timeframe=timeframe,
                available_bars=available_bars,
                required_bars=req.minimum_history_bars,
                warmup_bars=req.warmup_bars,
                data_completeness=round(completeness, 4),
                latest_timestamp=latest_timestamp,
                data_source=data_source,
                is_ready=False,
                message=f"Data gaps detected: completeness {completeness:.1%} < {req.minimum_data_completeness:.1%} required ({missing_bar_count} missing bars)",
            )

        # 7. Staleness check (for active sessions)
        if data_age_seconds is not None and data_age_seconds > max_staleness_seconds:
            return ModelReadinessResult(
                model_id=model_id,
                status=ModelReadinessStatus.DATA_STALE,
                timeframe=timeframe,
                available_bars=available_bars,
                required_bars=req.minimum_history_bars,
                warmup_bars=req.warmup_bars,
                data_completeness=round(completeness, 4),
                latest_timestamp=latest_timestamp,
                data_source=data_source,
                is_ready=False,
                message=f"Market data stale: data age {data_age_seconds:.0f}s > {max_staleness_seconds:.0f}s threshold",
            )

        # Fully ready
        return ModelReadinessResult(
            model_id=model_id,
            status=ModelReadinessStatus.READY,
            timeframe=timeframe,
            available_bars=available_bars,
            required_bars=req.minimum_history_bars,
            warmup_bars=req.warmup_bars,
            data_completeness=round(completeness, 4),
            latest_timestamp=latest_timestamp,
            data_source=data_source,
            is_ready=True,
            message=f"Data ready: {available_bars} bars satisfy {req.minimum_history_bars} minimum and {req.warmup_bars} warm-up bars",
        )

    def _register_canonical_models(self) -> None:
        """Register all canonical STOCK_BOT models and engines with evidence-based lookback."""

        # 1. Prediction Engine (Phase 9 Logistic Model)
        self.register(
            ModelDataRequirements(
                model_id="prediction_engine",
                model_version="phase9-logistic-v1",
                engine_name="Prediction Inference Engine",
                required_timeframes=("5m",),
                minimum_history_bars=50,
                warmup_bars=75,
                preferred_history_bars=375,
                maximum_history_bars=2250,
                required_features=(
                    "price_ema_9_distance_pct",
                    "price_ema_20_distance_pct",
                    "price_ema_50_distance_pct",
                    "rsi_14",
                    "macd_histogram",
                    "roc_14",
                    "vwap_distance_pct",
                    "atr_normalized",
                    "bb_width_normalized",
                    "realized_volatility_20",
                    "rvol_20",
                    "distance_to_support_pct",
                    "distance_to_resistance_pct",
                ),
                prediction_horizon="5m",
                minimum_data_completeness=0.95,
                dependency_reason=(
                    "Requires 50 bars for EMA 50, RVOL 20, and Realized Volatility 20; "
                    "75 bars (1 full NSE session) to warm up previous day high/low and opening range."
                ),
            )
        )

        # 2. Feature Engineering Engine (Phase 5 Feature Builder)
        self.register(
            ModelDataRequirements(
                model_id="feature_engine",
                model_version="v1.0",
                engine_name="Feature Engineering Engine",
                required_timeframes=("1m", "5m", "15m", "1h", "1D"),
                minimum_history_bars=50,
                warmup_bars=75,
                preferred_history_bars=375,
                maximum_history_bars=2250,
                required_features=(
                    "ema_9", "ema_20", "ema_50", "rsi_14", "atr_14",
                    "rvol_20", "realized_volatility_20", "vwap",
                ),
                prediction_horizon="5m",
                minimum_data_completeness=0.95,
                dependency_reason=(
                    "Longest rolling window is EMA 50 and RVOL 20. "
                    "Session anchors (opening range, previous day H/L) require 1 complete preceding session (75 bars)."
                ),
            )
        )

        # 3. Technical Indicator Engine (Phase 4)
        self.register(
            ModelDataRequirements(
                model_id="indicator_engine",
                model_version="phase4-indicators",
                engine_name="Technical Indicator Engine",
                required_timeframes=("1m", "5m", "15m", "1h", "1D"),
                minimum_history_bars=50,
                warmup_bars=50,
                preferred_history_bars=200,
                maximum_history_bars=1000,
                required_features=("open", "high", "low", "close", "volume"),
                prediction_horizon="None",
                minimum_data_completeness=0.95,
                dependency_reason=(
                    "EMA 50 and Bollinger Bands 20 require min_periods=50 to eliminate NaN edge values."
                ),
            )
        )

        # 4. Strategy Engine (Baseline Momentum Policy)
        self.register(
            ModelDataRequirements(
                model_id="strategy_engine",
                model_version="STRAT-v1.0",
                engine_name="Strategy Decision Engine",
                required_timeframes=("5m",),
                minimum_history_bars=50,
                warmup_bars=75,
                preferred_history_bars=375,
                maximum_history_bars=1500,
                required_features=("ema_20", "ema_50", "vwap", "rsi_14", "rvol_20"),
                prediction_horizon="5m",
                minimum_data_completeness=0.95,
                dependency_reason=(
                    "Strategy evaluates trend alignment across EMA 20/50, VWAP deviation, and volume expansion."
                ),
            )
        )

        # 5. Market Regime Detection Engine (Phase 6)
        self.register(
            ModelDataRequirements(
                model_id="regime_engine",
                model_version="phase6-regime",
                engine_name="Market Regime Detection Engine",
                required_timeframes=("5m", "1D"),
                minimum_history_bars=20,
                warmup_bars=30,
                preferred_history_bars=75,
                maximum_history_bars=1500,
                required_features=("market_return_3", "market_return_12", "market_volatility_20"),
                prediction_horizon="15m",
                minimum_data_completeness=0.90,
                dependency_reason=(
                    "Calculates rolling 20-period market volatility and 12-period return momentum."
                ),
            )
        )

        # 6. Signal Quality Validation Engine (Phase 8 SQV)
        self.register(
            ModelDataRequirements(
                model_id="signal_quality_engine",
                model_version="phase8-sqv",
                engine_name="Signal Quality Validation Engine",
                required_timeframes=("5m",),
                minimum_history_bars=150,
                warmup_bars=150,
                preferred_history_bars=750,
                maximum_history_bars=7500,
                required_features=("predicted_class", "probabilities", "close", "atr_14"),
                prediction_horizon="5m",
                minimum_data_completeness=0.98,
                dependency_reason=(
                    "Statistical evaluation across multiple distinct market sessions requires >= 150 bars "
                    "(2 full NSE sessions minimum) to generate a statistically meaningful trade sample."
                ),
            )
        )

        # 7. Risk & Volatility Sizing Engine
        self.register(
            ModelDataRequirements(
                model_id="risk_engine",
                model_version="phase5-risk",
                engine_name="Risk & Position Sizing Engine",
                required_timeframes=("5m", "1D"),
                minimum_history_bars=14,
                warmup_bars=28,
                preferred_history_bars=75,
                maximum_history_bars=250,
                required_features=("atr_14", "close", "high", "low"),
                prediction_horizon="intraday",
                minimum_data_completeness=0.95,
                dependency_reason=(
                    "Wilder's ATR 14 requires 28 bars (2x period) for exponential smoothing convergence."
                ),
            )
        )

        # 8. Screen Observer Multi-Timeframe Interpretation (S10)
        self.register(
            ModelDataRequirements(
                model_id="screen_observer",
                model_version="s10-multi-timeframe",
                engine_name="Screen Observer S10 Multi-Timeframe",
                required_timeframes=("5m", "1h", "1D"),
                minimum_history_bars=30,
                warmup_bars=30,
                preferred_history_bars=75,
                maximum_history_bars=375,
                required_features=("trend", "swing_high", "swing_low", "support", "resistance"),
                prediction_horizon="cross-timeframe",
                minimum_data_completeness=0.90,
                dependency_reason=(
                    "Requires 30 bars on 5m execution frame and at least 10 bars on 1h/1D trend frame to evaluate structural alignment."
                ),
            )
        )

        # 9. Chart Visualization Modules (1m, 5m, 15m, 1h, 1D)
        for tf, min_b, warm_b, pref_b, max_b, reason in [
            ("1m", 15, 60, 375, 750, "15 bars minimum display window; 60 bars (1h) warm-up; 375 bars for full session 09:15-15:30."),
            ("5m", 20, 75, 375, 1500, "20 bars minimum display window; 75 bars (1 full session) warm-up; 375 bars preferred."),
            ("15m", 10, 25, 125, 500, "10 bars minimum display window; 25 bars (1 full session) warm-up; 125 bars preferred."),
            ("1h", 5, 7, 35, 200, "5 bars minimum display window; 7 bars (1 full session) warm-up; 35 bars preferred."),
            ("1D", 5, 10, 60, 250, "5 days minimum display; 10 days warm-up; 60 days (~3 months) preferred lookback."),
        ]:
            self.register(
                ModelDataRequirements(
                    model_id=f"chart_{tf}",
                    model_version="chart-display-v1",
                    engine_name=f"Candlestick Chart ({tf})",
                    required_timeframes=(tf,),
                    minimum_history_bars=min_b,
                    warmup_bars=warm_b,
                    preferred_history_bars=pref_b,
                    maximum_history_bars=max_b,
                    required_features=("open", "high", "low", "close", "volume"),
                    prediction_horizon="visual",
                    minimum_data_completeness=0.90,
                    dependency_reason=reason,
                )
            )


# Global canonical singleton registry
MODEL_DATA_REGISTRY = ModelDataRequirementsRegistry()

__all__ = [
    "ModelReadinessStatus",
    "ModelDataRequirements",
    "ModelReadinessResult",
    "ModelDataRequirementsRegistry",
    "MODEL_DATA_REGISTRY",
    "normalize_data_source",
]
