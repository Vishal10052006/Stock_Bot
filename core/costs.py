"""Exact NSE Equity Intraday Cost & Microstructure Friction Engine.

Single source of truth:
    All statutory charges, broker fee schedules, GST base rules, and fallback
    liquidity-tier spread assumptions are loaded directly from
    ``config/costs/nse_intraday_equity_upstox.json``. Zero rate constants are
    duplicated in Python code.

Guarantees:
- Deterministic per-leg and round-trip cost calculations across effective dates
  and broker profiles (e.g. ``navia_intraday_equity``, ``upstox_intraday_equity``).
- Explicit configurability for ``gst_on_ipft`` (``True`` effective 2026-03-01) and
  ``rounding_mode`` (research default ``no_rounding`` vs. ``broker_rounding``,
  plus optional ``round_stt_to_rupee``).
- Bridges ``backtesting.slippage`` (``CONSERVATIVE_FALLBACK_LIQUIDITY_TIER`` or
  empirical 5-level book-walk VWAP) without duplicating rate constants.

Does not guarantee:
- Realized execution slippage without empirical 5-level depth calibration; see
  ``backtesting.slippage`` for depth-walk slippage estimation.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
from enum import Enum
from functools import lru_cache
import json
import logging
import math
from pathlib import Path
from typing import Any, Sequence

logger = logging.getLogger(__name__)

_DEFAULT_SCHEDULE_PATH = (
    Path(__file__).resolve().parents[1]
    / "config"
    / "costs"
    / "nse_intraday_equity_upstox.json"
)
_PAISE = Decimal("0.01")
_RUPEE = Decimal("1")


def _round_paise(value: float) -> float:
    return float(
        Decimal(str(round(float(value), 10))).quantize(_PAISE, rounding=ROUND_HALF_UP)
    )


def _round_rupee(value: float) -> float:
    return float(
        Decimal(str(round(float(value), 10))).quantize(_RUPEE, rounding=ROUND_HALF_UP)
    )


class BrokerPreset(str, Enum):
    ZERODHA_DISCOUNT = "zerodha_discount"
    NAVIA_ZERO = "navia_zero"
    NAVIA_INTRADAY_EQUITY = "navia_intraday_equity"
    UPSTOX_STANDARD = "upstox_standard"
    UPSTOX_INTRADAY_EQUITY = "upstox_intraday_equity"


class LiquidityTier(str, Enum):
    NIFTY50 = "nifty50"
    MIDCAP = "midcap"
    SMALLCAP = "smallcap"


def _parse_as_of_date(as_of_date: str | date | datetime | None) -> date | None:
    if as_of_date is None:
        return None
    if isinstance(as_of_date, datetime):
        return as_of_date.date()
    if isinstance(as_of_date, date):
        return as_of_date
    return date.fromisoformat(str(as_of_date).strip()[:10])


@lru_cache(maxsize=16)
def load_cost_schedule_payload(path: str | Path | None = None) -> dict[str, Any]:
    """Load the master JSON cost schedule payload from disk."""
    target = Path(path).resolve() if path is not None else _DEFAULT_SCHEDULE_PATH.resolve()
    payload = json.loads(target.read_text(encoding="utf-8"))
    if not isinstance(payload, dict):
        raise ValueError("cost schedule payload must be a JSON object")
    return payload


def _resolve_charges_for_date(
    payload: dict[str, Any],
    as_of: date | None,
) -> tuple[dict[str, Any], str, bool]:
    """Select the effective-dated charge map from the master JSON payload."""
    top_charges = payload.get("charges")
    if not isinstance(top_charges, dict):
        raise ValueError("cost schedule missing top-level 'charges' object")

    schedules = payload.get("effective_schedules")
    if not schedules:
        return top_charges, str(top_charges.get("exchange_txn", {}).get("as_of", "unknown")), False

    parsed: list[tuple[date, date | None, dict[str, Any], str]] = []
    for entry in schedules:
        eff_from_str = str(entry["effective_from"])
        eff_from = date.fromisoformat(eff_from_str)
        eff_to = date.fromisoformat(str(entry["effective_to"])) if entry.get("effective_to") else None
        charges = top_charges if entry.get("use_top_level_charges") else entry["charges"]
        parsed.append((eff_from, eff_to, charges, eff_from_str))
    parsed.sort(key=lambda item: item[0])

    if as_of is None:
        chosen = parsed[-1]
        return chosen[2], chosen[3], False

    matching = [
        item
        for item in parsed
        if item[0] <= as_of and (item[1] is None or as_of <= item[1])
    ]
    if matching:
        chosen = matching[-1]
        return chosen[2], chosen[3], False

    earliest = parsed[0]
    logger.warning(
        "Requested cost schedule as_of_date=%s precedes earliest effective_from=%s; "
        "falling back to %s (no pre-effective historical rates assumed).",
        as_of.isoformat(),
        earliest[3],
        earliest[3],
    )
    return earliest[2], earliest[3], True


def resolve_profile_entry(
    payload: dict[str, Any],
    profile: str,
) -> tuple[str, dict[str, Any]]:
    """Resolve canonical broker profile name and entry from payload."""
    norm = profile.strip().lower()
    profiles = payload.get("profiles", {})
    if norm in profiles:
        return norm, profiles[norm]
    for cname, entry in profiles.items():
        aliases = [str(a).strip().lower() for a in entry.get("aliases", [])]
        if norm in aliases:
            return cname, entry
    raise ValueError(f"Unknown broker profile {profile!r}; available: {sorted(profiles.keys())}")


def _default_statutory_rates() -> dict[str, Any]:
    payload = load_cost_schedule_payload()
    charges, eff_from, _ = _resolve_charges_for_date(payload, None)
    gst_entry = charges["gst"]
    return {
        "stt": float(charges["stt"]["value"]),
        "exchange_txn": float(charges["exchange_txn"]["value"]),
        "ipft": float(charges["ipft"]["value"]),
        "sebi": float(charges["sebi"]["value"]),
        "stamp_duty": float(charges["stamp_duty"]["value"]),
        "gst": float(gst_entry["value"]),
        "gst_on_ipft": bool(gst_entry.get("gst_on_ipft", False)),
        "effective_from": eff_from,
    }


@dataclass(frozen=True, slots=True)
class StatutorySchedule2026:
    """NSE Equity Intraday statutory rates derived strictly from the master JSON."""

    stt_sell_rate: float = field(default_factory=lambda: _default_statutory_rates()["stt"])
    exchange_txn_rate: float = field(default_factory=lambda: _default_statutory_rates()["exchange_txn"])
    ipft_rate: float = field(default_factory=lambda: _default_statutory_rates()["ipft"])
    sebi_fee_rate: float = field(default_factory=lambda: _default_statutory_rates()["sebi"])
    stamp_duty_buy_rate: float = field(default_factory=lambda: _default_statutory_rates()["stamp_duty"])
    gst_rate: float = field(default_factory=lambda: _default_statutory_rates()["gst"])
    gst_on_ipft: bool = field(default_factory=lambda: _default_statutory_rates()["gst_on_ipft"])
    effective_from: str = field(default_factory=lambda: _default_statutory_rates()["effective_from"])
    schedule_fallback: bool = False

    @classmethod
    def from_schedule(
        cls,
        *,
        as_of_date: str | date | datetime | None = None,
        gst_on_ipft: bool | None = None,
        schedule_path: str | Path | None = None,
    ) -> "StatutorySchedule2026":
        payload = load_cost_schedule_payload(schedule_path)
        as_of = _parse_as_of_date(as_of_date)
        charges, eff_from, is_fallback = _resolve_charges_for_date(payload, as_of)
        gst_entry = charges["gst"]
        use_gst_on_ipft = (
            bool(gst_on_ipft)
            if gst_on_ipft is not None
            else bool(gst_entry.get("gst_on_ipft", False))
        )
        return cls(
            stt_sell_rate=float(charges["stt"]["value"]),
            exchange_txn_rate=float(charges["exchange_txn"]["value"]),
            ipft_rate=float(charges["ipft"]["value"]),
            sebi_fee_rate=float(charges["sebi"]["value"]),
            stamp_duty_buy_rate=float(charges["stamp_duty"]["value"]),
            gst_rate=float(gst_entry["value"]),
            gst_on_ipft=use_gst_on_ipft,
            effective_from=eff_from,
            schedule_fallback=is_fallback,
        )


@dataclass(frozen=True, slots=True)
class BrokerSchedule:
    preset: BrokerPreset
    brokerage_rate: float
    brokerage_cap_inr: float
    auto_square_off_fee_inr: float
    fixed_monthly_costs_inr: float = 0.0
    verified: bool = True
    comparison_only: bool = False


def _load_broker_presets(schedule_path: str | Path | None = None) -> dict[BrokerPreset, BrokerSchedule]:
    payload = load_cost_schedule_payload(schedule_path)
    charges = payload["charges"]
    top_brok_rate = float(charges["brokerage"]["value"])
    top_brok_cap = float(charges["brokerage"].get("cap_per_order", {}).get("value", 0.0))

    mapping: dict[BrokerPreset, BrokerSchedule] = {}
    for preset in BrokerPreset:
        cname, entry = resolve_profile_entry(payload, preset.value)
        if entry.get("use_top_level_brokerage"):
            rate = top_brok_rate
            cap = top_brok_cap
        else:
            rate = float(entry["brokerage_rate"])
            cap = float(entry["brokerage_cap_per_order"])
        mapping[preset] = BrokerSchedule(
            preset=preset,
            brokerage_rate=rate,
            brokerage_cap_inr=cap,
            auto_square_off_fee_inr=float(entry.get("auto_square_off_fee_inr", 0.0)),
            fixed_monthly_costs_inr=float(entry.get("fixed_monthly_costs_inr", 0.0)),
            verified=bool(entry.get("verified", True)),
            comparison_only=bool(entry.get("comparison_only", False)),
        )
    return mapping


BROKER_PRESETS: dict[BrokerPreset, BrokerSchedule] = _load_broker_presets()


@dataclass(frozen=True, slots=True)
class SlippageTierConfig:
    tier: LiquidityTier
    round_trip_spread_bps: float
    vol_scale_k: float
    min_rt_bps: float
    max_rt_bps: float


def _load_liquidity_tiers(schedule_path: str | Path | None = None) -> dict[LiquidityTier, SlippageTierConfig]:
    payload = load_cost_schedule_payload(schedule_path)
    tiers = payload.get("liquidity_tiers", {})
    out: dict[LiquidityTier, SlippageTierConfig] = {}
    for tier in LiquidityTier:
        entry = tiers[tier.value]
        out[tier] = SlippageTierConfig(
            tier=tier,
            round_trip_spread_bps=float(entry["round_trip_spread_bps"]),
            vol_scale_k=float(entry["vol_scale_k"]),
            min_rt_bps=float(entry["min_rt_bps"]),
            max_rt_bps=float(entry["max_rt_bps"]),
        )
    return out


LIQUIDITY_TIERS: dict[LiquidityTier, SlippageTierConfig] = _load_liquidity_tiers()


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
    ipft_inr: float = 0.0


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
    """Exact NSE Equity Intraday cost & slippage calculator loaded from master JSON."""

    def __init__(
        self,
        preset: BrokerPreset | str = BrokerPreset.ZERODHA_DISCOUNT,
        liquidity_tier: LiquidityTier | str = LiquidityTier.NIFTY50,
        schedule: StatutorySchedule2026 | None = None,
        *,
        as_of_date: str | date | datetime | None = None,
        gst_on_ipft: bool | None = None,
        schedule_path: str | Path | None = None,
    ) -> None:
        self.preset = (
            preset
            if isinstance(preset, BrokerPreset)
            else BrokerPreset(str(preset).strip().lower())
        )
        self.liquidity_tier = (
            liquidity_tier
            if isinstance(liquidity_tier, LiquidityTier)
            else LiquidityTier(str(liquidity_tier).strip().lower())
        )
        presets_map = (
            BROKER_PRESETS if schedule_path is None else _load_broker_presets(schedule_path)
        )
        tiers_map = (
            LIQUIDITY_TIERS if schedule_path is None else _load_liquidity_tiers(schedule_path)
        )
        self.broker = presets_map[self.preset]
        self.tier_cfg = tiers_map[self.liquidity_tier]
        self.statutory = schedule or StatutorySchedule2026.from_schedule(
            as_of_date=as_of_date,
            gst_on_ipft=gst_on_ipft,
            schedule_path=schedule_path,
        )

    def leg_cost(
        self,
        *,
        side: str,
        price: float,
        quantity: float,
        round_to_paise: bool = True,
        stt_nearest_rupee: bool = False,
        round_stt_to_rupee: bool = False,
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
        stt_rupee = bool(stt_nearest_rupee or round_stt_to_rupee)
        stt_rnd = _round_rupee if (round_to_paise and stt_rupee) else rnd

        raw_brok = (
            min(self.broker.brokerage_rate * notional, self.broker.brokerage_cap_inr)
            if self.broker.brokerage_cap_inr > 0
            else self.broker.brokerage_rate * notional
        )
        brokerage = rnd(raw_brok)
        stt = stt_rnd(self.statutory.stt_sell_rate * notional) if side_norm == "SELL" else 0.0
        exch = rnd(self.statutory.exchange_txn_rate * notional)
        ipft = rnd(self.statutory.ipft_rate * notional)
        sebi = rnd(self.statutory.sebi_fee_rate * notional)
        stamp = rnd(self.statutory.stamp_duty_buy_rate * notional) if side_norm == "BUY" else 0.0
        gst_base = brokerage + exch + sebi + (ipft if self.statutory.gst_on_ipft else 0.0)
        gst = rnd(self.statutory.gst_rate * gst_base)
        total = rnd(brokerage + stt + exch + ipft + sebi + stamp + gst)

        return LegCostBreakdown(
            side=side_norm,
            notional_inr=notional,
            brokerage_inr=brokerage,
            stt_inr=stt,
            exchange_txn_inr=exch,
            ipft_inr=ipft,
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
        stt_nearest_rupee: bool = False,
        round_stt_to_rupee: bool = False,
    ) -> RoundTripCostBreakdown:
        dir_norm = direction.strip().upper()
        if dir_norm not in {"LONG", "SHORT"}:
            raise ValueError(f"Invalid direction: {direction!r}")

        entry_side = "BUY" if dir_norm == "LONG" else "SELL"
        exit_side = "SELL" if dir_norm == "LONG" else "BUY"
        stt_rupee = bool(stt_nearest_rupee or round_stt_to_rupee)

        entry_leg = self.leg_cost(
            side=entry_side,
            price=entry_price,
            quantity=quantity,
            round_to_paise=round_to_paise,
            stt_nearest_rupee=stt_rupee,
        )
        exit_leg = self.leg_cost(
            side=exit_side,
            price=exit_price,
            quantity=quantity,
            round_to_paise=round_to_paise,
            stt_nearest_rupee=stt_rupee,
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


def estimate_all_in_round_trip_with_slippage(
    *,
    symbol: str = "NIFTY50_PROXY",
    notional_inr: float = 100_000.0,
    preset: BrokerPreset | str = BrokerPreset.NAVIA_INTRADAY_EQUITY,
    slippage_tier: str = "high",
    time_bucket_30m: str = "10:15-10:45",
    direction: str = "LONG",
    as_of_date: str | date | datetime | None = None,
    depth_table_path: str | Path | None = None,
    entry_bids: Sequence[tuple[float, float]] | None = None,
    entry_asks: Sequence[tuple[float, float]] | None = None,
    exit_bids: Sequence[tuple[float, float]] | None = None,
    exit_asks: Sequence[tuple[float, float]] | None = None,
    round_to_paise: bool = False,
    round_stt_to_rupee: bool = False,
) -> dict[str, Any]:
    """Compute unified explicit statutory+brokerage costs bridged with ``backtesting.slippage``.

    Supports:
    1. Live 5-level LOB book-walk VWAP when ``entry_bids/asks`` & ``exit_bids/asks`` are supplied.
    2. Empirical recorded-depth Parquet table when >= 5 sessions exist at ``depth_table_path``.
    3. ``CONSERVATIVE_FALLBACK_LIQUIDITY_TIER`` (``high`` / ``medium`` / ``low``, with
       open/close 1.5x multiplier) otherwise — without duplicating slippage constants.
    """
    from backtesting.slippage import expected_slippage_bps, walk_order_book_5l

    model = CostModel2026(preset=preset, as_of_date=as_of_date)
    rt = model.round_trip_cost(
        entry_price=notional_inr,
        exit_price=notional_inr,
        quantity=1.0,
        direction=direction,
        round_to_paise=round_to_paise,
        round_stt_to_rupee=round_stt_to_rupee,
    )

    entry_side = "BUY" if direction.strip().upper() == "LONG" else "SELL"
    exit_side = "SELL" if entry_side == "BUY" else "BUY"

    if entry_bids is not None and entry_asks is not None and exit_bids is not None and exit_asks is not None:
        s_in = walk_order_book_5l(entry_bids, entry_asks, notional=notional_inr, side=entry_side)
        s_out = walk_order_book_5l(exit_bids, exit_asks, notional=notional_inr, side=exit_side)
        slip_in_bps = float(s_in.slippage_bps)
        slip_out_bps = float(s_out.slippage_bps)
        slip_source = "LIVE_BOOK_WALK_5L"
        exceeds_depth = bool(s_in.exceeds_depth or s_out.exceeds_depth)
    else:
        s_in_val = expected_slippage_bps(
            symbol=symbol,
            time_bucket_30m=time_bucket_30m,
            notional=notional_inr,
            side=entry_side,
            depth_table_path=depth_table_path,
            tier=slippage_tier,
        )
        s_out_val = expected_slippage_bps(
            symbol=symbol,
            time_bucket_30m=time_bucket_30m,
            notional=notional_inr,
            side=exit_side,
            depth_table_path=depth_table_path,
            tier=slippage_tier,
        )
        slip_in_bps = float(s_in_val)
        slip_out_bps = float(s_out_val)
        slip_source = s_in_val.source
        exceeds_depth = bool(s_in_val.quote.exceeds_depth or s_out_val.quote.exceeds_depth)

    slip_rt_bps = slip_in_bps + slip_out_bps
    slip_inr = float(notional_inr) * (slip_rt_bps / 10_000.0)
    if round_to_paise:
        slip_inr = _round_paise(slip_inr)
    all_in_inr = rt.explicit_inr + slip_inr
    all_in_bps = rt.explicit_bps + slip_rt_bps

    return {
        "preset": model.preset.value,
        "slippage_tier": slippage_tier,
        "slippage_source": slip_source,
        "exceeds_depth": exceeds_depth,
        "notional_inr": float(notional_inr),
        "explicit_bps": round(rt.explicit_bps, 6),
        "explicit_inr": float(rt.explicit_inr),
        "slippage_entry_bps": round(slip_in_bps, 6),
        "slippage_exit_bps": round(slip_out_bps, 6),
        "slippage_rt_bps": round(slip_rt_bps, 6),
        "slippage_inr": float(slip_inr),
        "all_in_bps": round(all_in_bps, 6),
        "all_in_inr": float(all_in_inr),
        "breakeven_gross_bps": round(all_in_bps, 6),
        "gst_on_ipft": model.statutory.gst_on_ipft,
        "effective_from": model.statutory.effective_from,
    }
