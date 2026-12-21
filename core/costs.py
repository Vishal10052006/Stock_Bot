"""Exact 2026 NSE Equity Intraday Cost & Microstructure Friction Engine.

Implements the canonical 2026 NSE Equity Intraday statutory schedule shared
across all broker presets:
- STT: 0.025% on sell value
- NSE Exchange Transaction Charge: 0.00307% on combined buy + sell turnover
- SEBI Turnover Fee: 0.0001% (INR 10 / crore) on total turnover
- Stamp Duty: 0.003% on buy value
- GST: 18% strictly on (brokerage + exchange_txn + sebi_fee)

Exposes three named broker presets:
1. ``zerodha_discount``: min(0.03%, INR 20) per executed order (DEFAULT)
2. ``navia_zero``: INR 0 brokerage (3.548 bps explicit statutory RT; optional INR 50 + GST auto-square-off penalty)
3. ``upstox_standard``: min(0.1%, INR 20) per executed order

Plus liquidity-tiered round-trip spread/slippage presets (Nifty 50, Midcap,
Smallcap) with volatility scaling, and the friction-adjusted break-even win rate
calculator: p_BE = (S + C) / (S * (R + 1)).
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, ROUND_HALF_UP
from enum import Enum
import math


_PAISE = Decimal("0.01")


def _round_paise(value: float) -> float:
    return float(Decimal(str(value)).quantize(_PAISE, rounding=ROUND_HALF_UP))


class BrokerPreset(str, Enum):
    ZERODHA_DISCOUNT = "zerodha_discount"
    NAVIA_ZERO = "navia_zero"
    UPSTOX_STANDARD = "upstox_standard"


class LiquidityTier(str, Enum):
    NIFTY50 = "nifty50"
    MIDCAP = "midcap"
    SMALLCAP = "smallcap"


@dataclass(frozen=True, slots=True)
class StatutorySchedule2026:
    """Exact 2026 NSE Equity Intraday statutory rates (fractions of notional)."""

    stt_sell_rate: float = 0.00025        # 0.025% sell-side
    exchange_txn_rate: float = 0.0000307  # 0.00307% both sides (NSE 2026)
    sebi_fee_rate: float = 0.000001       # 0.0001% both sides (INR 10 / crore)
    stamp_duty_buy_rate: float = 0.00003  # 0.003% buy-side
    gst_rate: float = 0.18                # 18% on (brokerage + exchange_txn + sebi_fee)


@dataclass(frozen=True, slots=True)
class BrokerSchedule:
    preset: BrokerPreset
    brokerage_rate: float
    brokerage_cap_inr: float
    auto_square_off_fee_inr: float = 50.0


BROKER_PRESETS: dict[BrokerPreset, BrokerSchedule] = {
    BrokerPreset.ZERODHA_DISCOUNT: BrokerSchedule(
        preset=BrokerPreset.ZERODHA_DISCOUNT,
        brokerage_rate=0.0003,
        brokerage_cap_inr=20.0,
    ),
    BrokerPreset.NAVIA_ZERO: BrokerSchedule(
        preset=BrokerPreset.NAVIA_ZERO,
        brokerage_rate=0.0,
        brokerage_cap_inr=0.0,
        auto_square_off_fee_inr=50.0,
    ),
    BrokerPreset.UPSTOX_STANDARD: BrokerSchedule(
        preset=BrokerPreset.UPSTOX_STANDARD,
        brokerage_rate=0.001,
        brokerage_cap_inr=20.0,
    ),
}


@dataclass(frozen=True, slots=True)
class SlippageTierConfig:
    tier: LiquidityTier
    round_trip_spread_bps: float
    vol_scale_k: float = 0.10
    min_rt_bps: float = 2.0
    max_rt_bps: float = 80.0


LIQUIDITY_TIERS: dict[LiquidityTier, SlippageTierConfig] = {
    LiquidityTier.NIFTY50: SlippageTierConfig(
        tier=LiquidityTier.NIFTY50,
        round_trip_spread_bps=4.0,
    ),
    LiquidityTier.MIDCAP: SlippageTierConfig(
        tier=LiquidityTier.MIDCAP,
        round_trip_spread_bps=15.0,
    ),
    LiquidityTier.SMALLCAP: SlippageTierConfig(
        tier=LiquidityTier.SMALLCAP,
        round_trip_spread_bps=30.0,
    ),
}


@dataclass(frozen=True, slots=True)
class LegCostBreakdown:
    side: str
    notional_inr: float
    brokerage_inr: float
    stt_inr: float
    exchange_txn_inr: float
    sebi_fee_inr: float
    stamp_duty_inr: float
    gst_inr: float
    total_explicit_inr: float


@dataclass(frozen=True, slots=True)
class RoundTripCostBreakdown:
    preset: BrokerPreset
    liquidity_tier: LiquidityTier
    buy_notional_inr: float
    sell_notional_inr: float
    explicit_inr: float
    explicit_bps: float
    slippage_inr: float
    slippage_bps: float
    penalty_inr: float
    all_in_inr: float
    all_in_bps: float
    entry_leg: LegCostBreakdown
    exit_leg: LegCostBreakdown


class CostModel2026:
    """Exact 2026 NSE Equity Intraday cost & slippage calculator."""

    def __init__(
        self,
        preset: BrokerPreset | str = BrokerPreset.ZERODHA_DISCOUNT,
        liquidity_tier: LiquidityTier | str = LiquidityTier.NIFTY50,
        schedule: StatutorySchedule2026 | None = None,
    ) -> None:
        self.preset = BrokerPreset(preset)
        self.liquidity_tier = LiquidityTier(liquidity_tier)
        self.broker = BROKER_PRESETS[self.preset]
        self.tier_cfg = LIQUIDITY_TIERS[self.liquidity_tier]
        self.statutory = schedule or StatutorySchedule2026()

    def leg_cost(
        self,
        *,
        side: str,
        price: float,
        quantity: float,
        round_to_paise: bool = True,
    ) -> LegCostBreakdown:
        side_norm = side.strip().upper()
        if side_norm not in {"BUY", "SELL"}:
            raise ValueError(f"Invalid side: {side!r}")
        if not math.isfinite(price) or price <= 0:
            raise ValueError(f"price must be finite and positive, got {price!r}")
        if not math.isfinite(quantity) or quantity <= 0:
            raise ValueError(f"quantity must be finite and positive, got {quantity!r}")

        notional = float(price) * float(quantity)
        rnd = _round_paise if round_to_paise else float

        raw_brok = min(self.broker.brokerage_rate * notional, self.broker.brokerage_cap_inr)
        brokerage = rnd(raw_brok)
        stt = rnd(self.statutory.stt_sell_rate * notional) if side_norm == "SELL" else 0.0
        exch = rnd(self.statutory.exchange_txn_rate * notional)
        sebi = rnd(self.statutory.sebi_fee_rate * notional)
        stamp = rnd(self.statutory.stamp_duty_buy_rate * notional) if side_norm == "BUY" else 0.0
        gst_base = brokerage + exch + sebi
        gst = rnd(self.statutory.gst_rate * gst_base)
        total = rnd(brokerage + stt + exch + sebi + stamp + gst)

        return LegCostBreakdown(
            side=side_norm,
            notional_inr=notional,
            brokerage_inr=brokerage,
            stt_inr=stt,
            exchange_txn_inr=exch,
            sebi_fee_inr=sebi,
            stamp_duty_inr=stamp,
            gst_inr=gst,
            total_explicit_inr=total,
        )

    def round_trip_slippage_bps(
        self,
        *,
        volatility_bps: float = 0.0,
        is_open_close_window: bool = False,
    ) -> float:
        if not math.isfinite(volatility_bps) or volatility_bps < 0:
            raise ValueError(f"volatility_bps must be finite and >= 0, got {volatility_bps!r}")
        raw_bps = self.tier_cfg.round_trip_spread_bps + self.tier_cfg.vol_scale_k * volatility_bps
        if is_open_close_window:
            raw_bps *= 1.5
        return min(self.tier_cfg.max_rt_bps, max(self.tier_cfg.min_rt_bps, raw_bps))

    def round_trip_cost(
        self,
        *,
        entry_price: float,
        exit_price: float,
        quantity: float,
        direction: str = "LONG",
        volatility_bps: float = 0.0,
        is_open_close_window: bool = False,
        broker_auto_square_off: bool = False,
        round_to_paise: bool = True,
    ) -> RoundTripCostBreakdown:
        dir_norm = direction.strip().upper()
        if dir_norm not in {"LONG", "SHORT"}:
            raise ValueError(f"Invalid direction: {direction!r}")

        entry_side = "BUY" if dir_norm == "LONG" else "SELL"
        exit_side = "SELL" if dir_norm == "LONG" else "BUY"

        entry_leg = self.leg_cost(
            side=entry_side, price=entry_price, quantity=quantity, round_to_paise=round_to_paise
        )
        exit_leg = self.leg_cost(
            side=exit_side, price=exit_price, quantity=quantity, round_to_paise=round_to_paise
        )

        buy_notional = entry_leg.notional_inr if entry_side == "BUY" else exit_leg.notional_inr
        sell_notional = exit_leg.notional_inr if exit_side == "SELL" else entry_leg.notional_inr
        avg_notional = 0.5 * (entry_leg.notional_inr + exit_leg.notional_inr)

        explicit_inr = entry_leg.total_explicit_inr + exit_leg.total_explicit_inr
        explicit_bps = (explicit_inr / avg_notional) * 10_000.0 if avg_notional > 0 else 0.0

        slip_bps = self.round_trip_slippage_bps(
            volatility_bps=volatility_bps,
            is_open_close_window=is_open_close_window,
        )
        slippage_inr = avg_notional * (slip_bps / 10_000.0)
        if round_to_paise:
            slippage_inr = _round_paise(slippage_inr)

        penalty_inr = 0.0
        if broker_auto_square_off and self.broker.auto_square_off_fee_inr > 0:
            penalty_inr = self.broker.auto_square_off_fee_inr * (1.0 + self.statutory.gst_rate)
            if round_to_paise:
                penalty_inr = _round_paise(penalty_inr)

        all_in_inr = explicit_inr + slippage_inr + penalty_inr
        all_in_bps = (all_in_inr / avg_notional) * 10_000.0 if avg_notional > 0 else 0.0

        return RoundTripCostBreakdown(
            preset=self.preset,
            liquidity_tier=self.liquidity_tier,
            buy_notional_inr=buy_notional,
            sell_notional_inr=sell_notional,
            explicit_inr=explicit_inr,
            explicit_bps=explicit_bps,
            slippage_inr=slippage_inr,
            slippage_bps=slip_bps,
            penalty_inr=penalty_inr,
            all_in_inr=all_in_inr,
            all_in_bps=all_in_bps,
            entry_leg=entry_leg,
            exit_leg=exit_leg,
        )

    def explicit_round_trip_bps(self, *, notional_inr: float = 100_000.0) -> float:
        """Return exact explicit statutory + brokerage round-trip bps at a given notional."""
        bd = self.round_trip_cost(
            entry_price=notional_inr,
            exit_price=notional_inr,
            quantity=1.0,
            volatility_bps=0.0,
            round_to_paise=False,
        )
        return bd.explicit_bps


def break_even_win_rate(
    *,
    stop_bps: float,
    reward_risk_ratio: float,
    friction_bps: float,
) -> float:
    """Compute friction-adjusted break-even win rate:

        p_BE = (S + C) / (S * (R + 1))

    where S = stop-loss distance (bps), R = reward-to-risk ratio, and
    C = all-in round-trip friction (bps).
    """
    if not all(math.isfinite(x) for x in (stop_bps, reward_risk_ratio, friction_bps)):
        raise ValueError("stop_bps, reward_risk_ratio, and friction_bps must be finite")
    if stop_bps <= 0:
        raise ValueError(f"stop_bps must be > 0, got {stop_bps!r}")
    if reward_risk_ratio <= 0:
        raise ValueError(f"reward_risk_ratio must be > 0, got {reward_risk_ratio!r}")
    if friction_bps < 0:
        raise ValueError(f"friction_bps must be >= 0, got {friction_bps!r}")
    return (stop_bps + friction_bps) / (stop_bps * (reward_risk_ratio + 1.0))
