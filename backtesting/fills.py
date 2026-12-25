"""Deterministic fill, slippage, and participation-limit model.

Supports:
1. Legacy fixed-bps mode (``mode="legacy_fixed"``, default for ``FillConfig()``)
   for exact backward-compatible reproduction of historical runs.
2. Dynamic NSE intraday slippage & participation-cap mode (``mode="nse_intraday"``),
   loaded from ``config/slippage/nse_intraday_slippage.json``.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import time
from enum import Enum
import json
import math
from pathlib import Path

import pandas as pd

from trading.strategy.models import StrategyDirection

_DEFAULT_SLIPPAGE_CONFIG_PATH = (
    Path(__file__).resolve().parents[1]
    / "config"
    / "slippage"
    / "nse_intraday_slippage.json"
)
_NSE_OPEN_TIME = time(9, 15)
_NSE_CLOSE_TIME = time(15, 30)


class FillType(str, Enum):
    MARKET = "MARKET"


def _is_open_or_close_window(
    timestamp: pd.Timestamp,
    *,
    window_minutes: int,
) -> bool:
    """Return True if timestamp falls in the first or last N minutes of NSE session."""
    if window_minutes <= 0:
        return False
    ts = pd.Timestamp(timestamp)
    if ts.tzinfo is None:
        ts = ts.tz_localize("Asia/Kolkata")
    else:
        ts = ts.tz_convert("Asia/Kolkata")

    session_open = ts.normalize() + pd.Timedelta(
        hours=_NSE_OPEN_TIME.hour, minutes=_NSE_OPEN_TIME.minute
    )
    session_close = ts.normalize() + pd.Timedelta(
        hours=_NSE_CLOSE_TIME.hour, minutes=_NSE_CLOSE_TIME.minute
    )
    window = pd.Timedelta(minutes=window_minutes)
    in_open = session_open <= ts < (session_open + window)
    in_close = (session_close - window) <= ts <= session_close
    return bool(in_open or in_close)


@dataclass(frozen=True, slots=True)
class FillConfig:
    """Execution assumptions used by historical simulation."""

    slippage_bps: float = 5.0
    fill_type: FillType = FillType.MARKET
    mode: str = "legacy_fixed"
    config_id: str = "legacy_fixed"
    base_bps: float = 2.0
    k_vol: float = 0.10
    k_size: float = 50.0
    min_bps: float = 1.0
    max_bps: float = 50.0
    open_close_window_minutes: int = 15
    open_close_multiplier: float = 1.5
    max_participation_rate: float = 0.10
    unfilled_behavior: str = "CANCEL"

    def __post_init__(self) -> None:
        if self.mode not in {"legacy_fixed", "nse_intraday"}:
            raise ValueError(f"unsupported FillConfig mode: {self.mode!r}")
        if self.unfilled_behavior not in {"CANCEL", "CARRY"}:
            raise ValueError(
                f"unfilled_behavior must be CANCEL or CARRY, got {self.unfilled_behavior!r}"
            )
        for name, val in (
            ("slippage_bps", self.slippage_bps),
            ("base_bps", self.base_bps),
            ("k_vol", self.k_vol),
            ("k_size", self.k_size),
            ("min_bps", self.min_bps),
            ("max_bps", self.max_bps),
            ("open_close_multiplier", self.open_close_multiplier),
            ("max_participation_rate", self.max_participation_rate),
        ):
            if not math.isfinite(float(val)) or float(val) < 0:
                raise ValueError(f"{name} must be finite and non-negative")
        if self.min_bps > self.max_bps:
            raise ValueError("min_bps must not exceed max_bps")
        if self.open_close_multiplier < 1.0:
            raise ValueError("open_close_multiplier must be >= 1.0")
        if not 0.0 < self.max_participation_rate <= 1.0:
            raise ValueError("max_participation_rate must be in (0, 1]")

    @classmethod
    def legacy(cls, *, slippage_bps: float = 5.0) -> "FillConfig":
        """Explicit constructor for the legacy fixed-bps slippage model."""
        return cls(
            slippage_bps=slippage_bps,
            mode="legacy_fixed",
            config_id="legacy_fixed",
        )

    def scaled(self, multiplier: float) -> "FillConfig":
        """Return a deterministic slippage stress copy with rates scaled by multiplier."""
        m = float(multiplier)
        if not math.isfinite(m) or m <= 0.0:
            raise ValueError(f"slippage multiplier must be finite and positive, got {multiplier!r}")
        if self.mode == "legacy_fixed":
            return FillConfig(
                slippage_bps=float(self.slippage_bps) * m,
                fill_type=self.fill_type,
                mode=self.mode,
                config_id=f"{self.config_id}:x{m:g}",
            )
        return FillConfig(
            slippage_bps=float(self.slippage_bps) * m,
            fill_type=self.fill_type,
            mode=self.mode,
            config_id=f"{self.config_id}:x{m:g}",
            base_bps=float(self.base_bps) * m,
            k_vol=float(self.k_vol) * m,
            k_size=float(self.k_size) * m,
            min_bps=float(self.min_bps) * m,
            max_bps=float(self.max_bps) * m,
            open_close_window_minutes=self.open_close_window_minutes,
            open_close_multiplier=self.open_close_multiplier,
            max_participation_rate=self.max_participation_rate,
            unfilled_behavior=self.unfilled_behavior,
        )

    @classmethod
    def from_json(cls, path: str | Path) -> "FillConfig":
        """Load and validate a versioned NSE intraday slippage config JSON."""
        payload = json.loads(Path(path).read_text(encoding="utf-8"))
        params = payload["parameters"]
        return cls(
            mode="nse_intraday",
            config_id=str(payload["config_id"]),
            base_bps=float(params["base_bps"]["value"]),
            k_vol=float(params["k_vol"]["value"]),
            k_size=float(params["k_size"]["value"]),
            min_bps=float(params["min_bps"]["value"]),
            max_bps=float(params["max_bps"]["value"]),
            open_close_window_minutes=int(params["open_close_window_minutes"]["value"]),
            open_close_multiplier=float(params["open_close_multiplier"]["value"]),
            max_participation_rate=float(params["max_participation_rate"]["value"]),
            unfilled_behavior=str(params["unfilled_behavior"]["value"]).upper(),
        )

    @classmethod
    def nse_intraday(cls) -> "FillConfig":
        """Load the default versioned NSE intraday slippage config."""
        return cls.from_json(_DEFAULT_SLIPPAGE_CONFIG_PATH)

    @classmethod
    def from_conservative_tier(
        cls,
        *,
        tier: str = "high",
        notional_inr: float = 100_000.0,
        time_bucket_30m: str = "12:00-12:30",
        open_close_multiplier: float = 1.5,
    ) -> "FillConfig":
        """Bridge Phase 1 CONSERVATIVE_FALLBACK_LIQUIDITY_TIER slippage into FillConfig."""
        from backtesting.slippage import estimate_slippage

        quote = estimate_slippage(
            symbol="NIFTY50_PROXY",
            time_bucket_30m=time_bucket_30m,
            notional=notional_inr,
            side="BUY",
            tier=tier,
        )
        per_leg = float(quote.slippage_bps)
        return cls(
            mode="nse_intraday",
            config_id=f"{quote.source}:{tier}:{int(notional_inr)}",
            base_bps=per_leg,
            k_vol=0.0,
            k_size=0.0,
            min_bps=per_leg,
            max_bps=max(per_leg * max(1.0, float(open_close_multiplier)), 50.0),
            open_close_window_minutes=15,
            open_close_multiplier=float(open_close_multiplier),
            max_participation_rate=0.10,
            unfilled_behavior="CANCEL",
        )


@dataclass(frozen=True, slots=True)
class SimulatedFill:
    """Immutable simulated execution result."""

    requested_price: float
    fill_price: float
    quantity: float
    slippage_cost: float
    fill_type: FillType
    unfilled_quantity: float = 0.0
    slippage_bps_applied: float = 0.0
    rejected: bool = False
    rejection_reason: str | None = None


class FillModel:
    """Deterministic directional slippage and participation-limit model."""

    def __init__(self, config: FillConfig | None = None) -> None:
        self.config = config or FillConfig()

    def fill(
        self,
        *,
        price: float,
        quantity: float,
        direction: StrategyDirection,
        volatility_bps: float | None = None,
        bar_volume: float | None = None,
        timestamp: pd.Timestamp | None = None,
    ) -> SimulatedFill:
        if not math.isfinite(float(price)) or price <= 0:
            raise ValueError("price must be positive and finite")

        if not math.isfinite(float(quantity)) or quantity <= 0:
            raise ValueError("quantity must be positive and finite")

        if direction is StrategyDirection.NO_TRADE:
            raise ValueError("NO_TRADE cannot be filled")

        if self.config.mode == "legacy_fixed":
            rate = self.config.slippage_bps / 10_000.0
            if direction is StrategyDirection.LONG:
                fill_price = price * (1.0 + rate)
            else:
                fill_price = price * (1.0 - rate)
            slippage_cost = price * quantity * rate
            return SimulatedFill(
                requested_price=price,
                fill_price=fill_price,
                quantity=quantity,
                slippage_cost=slippage_cost,
                fill_type=self.config.fill_type,
                unfilled_quantity=0.0,
                slippage_bps_applied=float(self.config.slippage_bps),
                rejected=False,
            )

        # Realistic NSE intraday mode
        if (
            bar_volume is None
            or not math.isfinite(float(bar_volume))
            or float(bar_volume) <= 0
        ):
            return SimulatedFill(
                requested_price=float(price),
                fill_price=float(price),
                quantity=0.0,
                slippage_cost=0.0,
                fill_type=self.config.fill_type,
                unfilled_quantity=float(quantity),
                slippage_bps_applied=0.0,
                rejected=True,
                rejection_reason="missing_or_zero_volume",
            )

        vol_clean = float(bar_volume)
        max_fill_qty = vol_clean * self.config.max_participation_rate
        filled_qty = min(float(quantity), max_fill_qty)
        unfilled_qty = max(0.0, float(quantity) - filled_qty)

        if filled_qty <= 0.0:
            return SimulatedFill(
                requested_price=float(price),
                fill_price=float(price),
                quantity=0.0,
                slippage_cost=0.0,
                fill_type=self.config.fill_type,
                unfilled_quantity=float(quantity),
                slippage_bps_applied=0.0,
                rejected=True,
                rejection_reason="zero_participation_capacity",
            )

        vol_bps = (
            max(0.0, float(volatility_bps))
            if volatility_bps is not None and math.isfinite(float(volatility_bps))
            else 0.0
        )
        size_ratio = filled_qty / vol_clean
        raw_bps = (
            self.config.base_bps
            + self.config.k_vol * vol_bps
            + self.config.k_size * size_ratio
        )
        if timestamp is not None and _is_open_or_close_window(
            timestamp,
            window_minutes=self.config.open_close_window_minutes,
        ):
            raw_bps *= self.config.open_close_multiplier

        applied_bps = min(
            self.config.max_bps,
            max(self.config.min_bps, raw_bps),
        )
        rate = applied_bps / 10_000.0
        if direction is StrategyDirection.LONG:
            fill_price = float(price) * (1.0 + rate)
        else:
            fill_price = float(price) * (1.0 - rate)

        slippage_cost = float(price) * filled_qty * rate
        return SimulatedFill(
            requested_price=float(price),
            fill_price=fill_price,
            quantity=filled_qty,
            slippage_cost=slippage_cost,
            fill_type=self.config.fill_type,
            unfilled_quantity=unfilled_qty,
            slippage_bps_applied=applied_bps,
            rejected=False,
        )
