"""Configurable and realistic NSE intraday transaction-cost model.

Single source of truth:
    All broker and statutory rates derive from
    ``config/costs/nse_intraday_equity_upstox.json`` via ``core.costs``'s
    schedule resolver. No rate constants are duplicated here.

Supports:
1. Legacy symmetric bps mode (``mode="legacy_bps"``, default for ``CostConfig()``)
   for exact backward-compatible reproduction of historical runs.
2. Side-aware NSE intraday equity mode (``mode="nse_intraday"``), keyed by
   broker profile (``navia_intraday_equity``, ``upstox_intraday_equity``,
   ``upstox_standard``, ``zerodha_discount``) and effective date.

Guarantees:
- Deterministic per-leg and round-trip breakdowns under both ``no_rounding``
  and ``broker_rounding``.
- Exposes ``round_trip_cost_bps`` and ``breakeven_gross_bps``.

Does not guarantee:
- Realized execution slippage; combine with ``backtesting.slippage`` or
  ``FillModel`` for market-impact costs.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, ROUND_HALF_UP
import json
import logging
import math
from pathlib import Path
from typing import Any

from core.costs import (
    StatutorySchedule2026,
    load_cost_schedule_payload,
    resolve_profile_entry,
)
from trading.strategy.models import StrategyDirection

logger = logging.getLogger(__name__)

_DEFAULT_UPSTOX_CONFIG_PATH = (
    Path(__file__).resolve().parents[1]
    / "config"
    / "costs"
    / "nse_intraday_equity_upstox.json"
)
_REQUIRED_CHARGE_KEYS = (
    "brokerage",
    "stt",
    "exchange_txn",
    "sebi",
    "ipft",
    "stamp_duty",
    "gst",
)
_PAISE = Decimal("0.01")
_RUPEE = Decimal("1")


def round_paise(value: float) -> float:
    """Round an INR amount to 2 decimal places (paise) using ROUND_HALF_UP."""
    if not math.isfinite(float(value)):
        raise ValueError("monetary amount must be finite")
    quantized = Decimal(str(round(float(value), 10))).quantize(
        _PAISE,
        rounding=ROUND_HALF_UP,
    )
    return float(quantized)


def round_rupee(value: float) -> float:
    """Round an INR amount to the nearest whole rupee using ROUND_HALF_UP."""
    if not math.isfinite(float(value)):
        raise ValueError("monetary amount must be finite")
    quantized = Decimal(str(round(float(value), 10))).quantize(
        _RUPEE,
        rounding=ROUND_HALF_UP,
    )
    return float(quantized)


def normalize_order_side(side: str | StrategyDirection | None) -> str:
    """Normalize a side or StrategyDirection into 'BUY' or 'SELL'."""
    if isinstance(side, StrategyDirection):
        if side is StrategyDirection.LONG:
            return "BUY"
        if side is StrategyDirection.SHORT:
            return "SELL"
        raise ValueError("NO_TRADE cannot have an order side")
    if isinstance(side, str):
        normalized = side.strip().upper()
        if normalized in {"BUY", "LONG"}:
            return "BUY"
        if normalized in {"SELL", "SHORT"}:
            return "SELL"
    raise ValueError(f"invalid order side: {side!r}")


def validate_cost_config_payload(payload: dict[str, Any]) -> tuple[str, ...]:
    """Validate a versioned JSON cost schedule and return any UNVERIFIED fields."""
    if not isinstance(payload, dict):
        raise ValueError("cost config payload must be a JSON object")

    for required in ("schema_version", "config_id", "rounding_rule", "charges"):
        if required not in payload or not payload[required]:
            raise ValueError(f"cost config missing required field: {required}")

    charges = payload["charges"]
    if not isinstance(charges, dict):
        raise ValueError("cost config 'charges' must be an object")

    unverified: list[str] = []
    for key in _REQUIRED_CHARGE_KEYS:
        if key not in charges or not isinstance(charges[key], dict):
            raise ValueError(f"cost config missing charge entry: {key}")
        entry = charges[key]
        for meta in ("value", "unit", "source_url", "as_of", "verified"):
            if meta not in entry:
                raise ValueError(
                    f"cost config charge '{key}' missing metadata field '{meta}'"
                )
        val = entry["value"]
        if val == "UNVERIFIED" or entry["verified"] is False:
            unverified.append(key)
        else:
            numeric_val = float(val)
            if not math.isfinite(numeric_val) or numeric_val < 0:
                raise ValueError(
                    f"cost config charge '{key}' value must be finite and non-negative"
                )

        if key == "brokerage" and "cap_per_order" in entry:
            cap = entry["cap_per_order"]
            if not isinstance(cap, dict):
                raise ValueError("brokerage.cap_per_order must be an object")
            for meta in ("value", "unit", "source_url", "as_of", "verified"):
                if meta not in cap:
                    raise ValueError(
                        f"brokerage.cap_per_order missing metadata field '{meta}'"
                    )
            if cap["value"] == "UNVERIFIED" or cap["verified"] is False:
                unverified.append("brokerage.cap_per_order")
            else:
                cap_val = float(cap["value"])
                if not math.isfinite(cap_val) or cap_val < 0:
                    raise ValueError(
                        "brokerage.cap_per_order value must be finite and non-negative"
                    )

    return tuple(unverified)


@dataclass(frozen=True, slots=True)
class CostConfig:
    """Configurable transaction-cost assumptions derived from the master JSON."""

    brokerage_bps: float = 0.0
    exchange_txn_bps: float = 0.0
    stt_bps: float = 0.0
    gst_bps: float = 0.0
    sebi_bps: float = 0.0
    stamp_duty_bps: float = 0.0

    mode: str = "legacy_bps"
    config_id: str = "legacy_bps"
    profile: str = "legacy_bps"
    effective_from: str = ""
    brokerage_rate: float = 0.0
    brokerage_cap_per_order: float = 0.0
    stt_rate_sell: float = 0.0
    exchange_txn_rate: float = 0.0
    sebi_rate: float = 0.0
    ipft_rate: float = 0.0
    stamp_duty_rate_buy: float = 0.0
    gst_rate: float = 0.0
    gst_on_ipft: bool = False
    round_to_paise: bool = False
    rounding_mode: str = "no_rounding"
    stt_nearest_rupee: bool = False
    fixed_monthly_costs_inr: float = 0.0
    unverified_fields: tuple[str, ...] = field(default=())

    def __post_init__(self) -> None:
        if self.mode not in {"legacy_bps", "nse_intraday"}:
            raise ValueError(f"unsupported CostConfig mode: {self.mode!r}")
        if self.rounding_mode not in {"no_rounding", "broker_rounding"}:
            raise ValueError(
                f"rounding_mode must be 'no_rounding' or 'broker_rounding', got {self.rounding_mode!r}"
            )

        values = (
            self.brokerage_bps,
            self.exchange_txn_bps,
            self.stt_bps,
            self.gst_bps,
            self.sebi_bps,
            self.stamp_duty_bps,
            self.brokerage_rate,
            self.brokerage_cap_per_order,
            self.stt_rate_sell,
            self.exchange_txn_rate,
            self.sebi_rate,
            self.ipft_rate,
            self.stamp_duty_rate_buy,
            self.gst_rate,
            self.fixed_monthly_costs_inr,
        )

        if any(
            not math.isfinite(float(value)) or value < 0
            for value in values
        ):
            raise ValueError(
                "transaction costs must be finite and non-negative"
            )

    @classmethod
    def legacy(
        cls,
        *,
        brokerage_bps: float = 0.0,
        exchange_txn_bps: float = 0.0,
        stt_bps: float = 0.0,
        gst_bps: float = 0.0,
        sebi_bps: float = 0.0,
        stamp_duty_bps: float = 0.0,
    ) -> "CostConfig":
        """Explicit constructor for the legacy symmetric bps cost model."""
        return cls(
            brokerage_bps=brokerage_bps,
            exchange_txn_bps=exchange_txn_bps,
            stt_bps=stt_bps,
            gst_bps=gst_bps,
            sebi_bps=sebi_bps,
            stamp_duty_bps=stamp_duty_bps,
            mode="legacy_bps",
            config_id="legacy_bps",
            profile="legacy_bps",
        )

    @classmethod
    def from_json(
        cls,
        path: str | Path,
        *,
        profile: str | None = None,
        as_of_date: str | date | datetime | None = None,
        gst_on_ipft: bool | None = None,
        rounding_mode: str = "broker_rounding",
        stt_nearest_rupee: bool = False,
        round_stt_to_rupee: bool = False,
    ) -> "CostConfig":
        """Load and validate the master effective-dated NSE intraday JSON schedule."""
        config_path = Path(path)
        payload = json.loads(config_path.read_text(encoding="utf-8"))
        unverified_list = list(validate_cost_config_payload(payload))

        statutory = StatutorySchedule2026.from_schedule(
            as_of_date=as_of_date,
            gst_on_ipft=gst_on_ipft,
            schedule_path=config_path,
        )
        charges = payload["charges"]
        fixed_monthly = 0.0

        if profile is None:
            cname = "upstox_standard"
            raw_brok = charges["brokerage"]["value"]
            brok_rate = 0.0 if raw_brok == "UNVERIFIED" else float(raw_brok)
            cap_entry = charges["brokerage"].get("cap_per_order")
            if cap_entry is not None:
                raw_cap = cap_entry["value"]
                cap_val = 0.0 if raw_cap == "UNVERIFIED" else float(raw_cap)
            else:
                cap_val = float("inf")
        else:
            cname, pentry = resolve_profile_entry(payload, profile)
            if pentry.get("use_top_level_brokerage"):
                brok_rate = float(charges["brokerage"]["value"])
                cap_val = float(charges["brokerage"].get("cap_per_order", {}).get("value", 0.0))
            else:
                brok_rate = float(pentry["brokerage_rate"])
                cap_val = float(pentry["brokerage_cap_per_order"])
            fixed_monthly = float(pentry.get("fixed_monthly_costs_inr", 0.0))
            if pentry.get("verified") is False and f"profile.{cname}" not in unverified_list:
                unverified_list.append(f"profile.{cname}")

        unverified = tuple(unverified_list)
        if unverified:
            logger.warning(
                "UNVERIFIED cost rate(s) in %s: %s",
                config_path,
                ", ".join(unverified),
            )

        return cls(
            mode="nse_intraday",
            config_id=(
                str(payload["config_id"])
                if profile is None
                else f"{payload['config_id']}:{cname}:{rounding_mode}"
            ),
            profile=cname,
            effective_from=statutory.effective_from,
            brokerage_rate=brok_rate,
            brokerage_cap_per_order=cap_val,
            stt_rate_sell=statutory.stt_sell_rate,
            exchange_txn_rate=statutory.exchange_txn_rate,
            sebi_rate=statutory.sebi_fee_rate,
            ipft_rate=statutory.ipft_rate,
            stamp_duty_rate_buy=statutory.stamp_duty_buy_rate,
            gst_rate=statutory.gst_rate,
            gst_on_ipft=statutory.gst_on_ipft,
            round_to_paise=(rounding_mode == "broker_rounding"),
            rounding_mode=rounding_mode,
            stt_nearest_rupee=bool(stt_nearest_rupee or round_stt_to_rupee),
            fixed_monthly_costs_inr=fixed_monthly,
            unverified_fields=unverified,
        )

    @classmethod
    def nse_intraday_upstox(cls) -> "CostConfig":
        """Load the default versioned NSE equity intraday schedule JSON."""
        return cls.from_json(_DEFAULT_UPSTOX_CONFIG_PATH)

    @classmethod
    def for_profile(
        cls,
        profile: str = "navia_intraday_equity",
        *,
        as_of_date: str | date | datetime | None = None,
        rounding_mode: str = "no_rounding",
        gst_on_ipft: bool | None = None,
        stt_nearest_rupee: bool = False,
        round_stt_to_rupee: bool = False,
        path: str | Path | None = None,
    ) -> "CostConfig":
        """Load a broker-profile-keyed cost config from the single master schedule."""
        target = Path(path) if path is not None else _DEFAULT_UPSTOX_CONFIG_PATH
        return cls.from_json(
            target,
            profile=profile,
            as_of_date=as_of_date,
            gst_on_ipft=gst_on_ipft,
            rounding_mode=rounding_mode,
            stt_nearest_rupee=bool(stt_nearest_rupee or round_stt_to_rupee),
        )

    @classmethod
    def from_2026_preset(
        cls,
        preset: str = "zerodha_discount",
        *,
        rounding_mode: str = "broker_rounding",
        as_of_date: str | date | datetime | None = None,
        gst_on_ipft: bool | None = None,
    ) -> "CostConfig":
        """Construct a CostConfig from the master schedule by broker preset/profile."""
        cfg = cls.for_profile(
            preset,
            as_of_date=as_of_date,
            rounding_mode=rounding_mode,
            gst_on_ipft=gst_on_ipft,
        )
        return CostConfig(
            mode=cfg.mode,
            config_id=f"nse_2026_{cfg.profile}",
            profile=cfg.profile,
            effective_from=cfg.effective_from,
            brokerage_rate=cfg.brokerage_rate,
            brokerage_cap_per_order=cfg.brokerage_cap_per_order,
            stt_rate_sell=cfg.stt_rate_sell,
            exchange_txn_rate=cfg.exchange_txn_rate,
            sebi_rate=cfg.sebi_rate,
            ipft_rate=cfg.ipft_rate,
            stamp_duty_rate_buy=cfg.stamp_duty_rate_buy,
            gst_rate=cfg.gst_rate,
            gst_on_ipft=cfg.gst_on_ipft,
            round_to_paise=cfg.round_to_paise,
            rounding_mode=cfg.rounding_mode,
            stt_nearest_rupee=cfg.stt_nearest_rupee,
            fixed_monthly_costs_inr=cfg.fixed_monthly_costs_inr,
            unverified_fields=cfg.unverified_fields,
        )


def load_cost_config(
    path: str | Path | None = None,
    *,
    profile: str | None = None,
    as_of_date: str | date | datetime | None = None,
    rounding_mode: str = "broker_rounding",
) -> CostConfig:
    """Load a CostConfig from JSON, defaulting to the master NSE intraday schedule."""
    if path is None and profile is None and as_of_date is None and rounding_mode == "broker_rounding":
        return CostConfig.nse_intraday_upstox()
    return CostConfig.from_json(
        path or _DEFAULT_UPSTOX_CONFIG_PATH,
        profile=profile,
        as_of_date=as_of_date,
        rounding_mode=rounding_mode,
    )


@dataclass(frozen=True, slots=True)
class CostBreakdown:
    """Auditable per-leg cost calculation."""

    notional: float
    brokerage: float
    exchange_transaction: float
    stt: float
    gst: float
    sebi: float
    stamp_duty: float
    ipft: float = 0.0
    side: str = "BOTH"

    @property
    def total(self) -> float:
        return (
            self.brokerage
            + self.exchange_transaction
            + self.stt
            + self.gst
            + self.sebi
            + self.ipft
            + self.stamp_duty
        )

    def to_dict(self) -> dict[str, float | str]:
        return {
            "side": self.side,
            "notional": float(self.notional),
            "brokerage": float(self.brokerage),
            "exchange_transaction": float(self.exchange_transaction),
            "stt": float(self.stt),
            "gst": float(self.gst),
            "sebi": float(self.sebi),
            "ipft": float(self.ipft),
            "stamp_duty": float(self.stamp_duty),
            "total": float(self.total),
        }


@dataclass(frozen=True, slots=True)
class RoundTripCostSummary:
    """Complete per-leg and aggregate round-trip cost report."""

    profile: str
    as_of_date: str | None
    effective_from: str
    side_first: str
    rounding_mode: str
    gst_on_ipft: bool
    notional_entry: float
    notional_exit: float
    avg_notional: float
    entry_leg: CostBreakdown
    exit_leg: CostBreakdown
    total_inr: float
    total_bps: float
    statutory_bps: float
    brokerage_bps: float
    unverified_fields: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "profile": self.profile,
            "as_of_date": self.as_of_date,
            "effective_from": self.effective_from,
            "side_first": self.side_first,
            "rounding_mode": self.rounding_mode,
            "gst_on_ipft": self.gst_on_ipft,
            "notional_entry": self.notional_entry,
            "notional_exit": self.notional_exit,
            "avg_notional": self.avg_notional,
            "entry_leg": self.entry_leg.to_dict(),
            "exit_leg": self.exit_leg.to_dict(),
            "total_inr": self.total_inr,
            "total_bps": self.total_bps,
            "statutory_bps": self.statutory_bps,
            "brokerage_bps": self.brokerage_bps,
            "unverified_fields": list(self.unverified_fields),
        }


class TransactionCostModel:
    """Deterministic configurable transaction-cost calculator."""

    def __init__(self, config: CostConfig | None = None) -> None:
        self.config = config or CostConfig()

    def calculate(
        self,
        *,
        price: float,
        quantity: float,
        side: str | StrategyDirection | None = None,
        rounding_mode: str | None = None,
    ) -> CostBreakdown:
        if not math.isfinite(float(price)) or price <= 0:
            raise ValueError("price must be positive and finite")

        if not math.isfinite(float(quantity)) or quantity <= 0:
            raise ValueError("quantity must be positive and finite")

        notional = float(price) * float(quantity)

        if self.config.mode == "legacy_bps":
            def bps(value: float) -> float:
                return notional * value / 10_000.0

            return CostBreakdown(
                notional=notional,
                brokerage=bps(self.config.brokerage_bps),
                exchange_transaction=bps(self.config.exchange_txn_bps),
                stt=bps(self.config.stt_bps),
                gst=bps(self.config.gst_bps),
                sebi=bps(self.config.sebi_bps),
                stamp_duty=bps(self.config.stamp_duty_bps),
                ipft=0.0,
                side="BOTH" if side is None else normalize_order_side(side),
            )

        if self.config.unverified_fields:
            logger.warning(
                "Using UNVERIFIED cost rate(s) in %s: %s",
                self.config.config_id,
                ", ".join(self.config.unverified_fields),
            )

        order_side = normalize_order_side(side)
        effective_rounding = (
            rounding_mode
            if rounding_mode is not None
            else ("broker_rounding" if self.config.round_to_paise else "no_rounding")
        )
        if effective_rounding not in {"no_rounding", "broker_rounding"}:
            raise ValueError(f"Invalid rounding_mode: {effective_rounding!r}")

        use_broker_round = effective_rounding == "broker_rounding"
        rounder = round_paise if use_broker_round else (lambda v: float(v))
        stt_rounder = (
            round_rupee
            if (use_broker_round and self.config.stt_nearest_rupee)
            else rounder
        )

        raw_brokerage = notional * self.config.brokerage_rate
        if self.config.brokerage_cap_per_order > 0:
            raw_brokerage = min(self.config.brokerage_cap_per_order, raw_brokerage)
        brokerage = rounder(raw_brokerage)

        exchange_transaction = rounder(notional * self.config.exchange_txn_rate)
        sebi = rounder(notional * self.config.sebi_rate)
        ipft = rounder(notional * self.config.ipft_rate)

        stt = stt_rounder(notional * self.config.stt_rate_sell) if order_side == "SELL" else 0.0
        stamp_duty = (
            rounder(notional * self.config.stamp_duty_rate_buy)
            if order_side == "BUY"
            else 0.0
        )

        taxable_services = (
            brokerage
            + exchange_transaction
            + sebi
            + (ipft if self.config.gst_on_ipft else 0.0)
        )
        gst = rounder(taxable_services * self.config.gst_rate)

        return CostBreakdown(
            notional=notional,
            brokerage=brokerage,
            exchange_transaction=exchange_transaction,
            stt=stt,
            gst=gst,
            sebi=sebi,
            stamp_duty=stamp_duty,
            ipft=ipft,
            side=order_side,
        )


def round_trip_cost_breakdown(
    notional: float,
    side_first: str | StrategyDirection = "BUY",
    profile: str = "navia_intraday_equity",
    as_of_date: str | date | datetime | None = None,
    *,
    exit_notional: float | None = None,
    rounding_mode: str = "no_rounding",
    gst_on_ipft: bool | None = None,
    stt_nearest_rupee: bool = False,
    round_stt_to_rupee: bool = False,
    schedule_path: str | Path | None = None,
) -> RoundTripCostSummary:
    """Compute per-leg and total round-trip costs for an intraday equity trade."""
    entry_notional = float(notional)
    exit_n = float(exit_notional) if exit_notional is not None else entry_notional
    if not math.isfinite(entry_notional) or entry_notional <= 0:
        raise ValueError(f"notional must be finite and positive, got {notional!r}")
    if not math.isfinite(exit_n) or exit_n <= 0:
        raise ValueError(f"exit_notional must be finite and positive, got {exit_notional!r}")

    entry_side = normalize_order_side(side_first)
    exit_side = "SELL" if entry_side == "BUY" else "BUY"
    stt_rupee = bool(stt_nearest_rupee or round_stt_to_rupee)

    cfg = CostConfig.for_profile(
        profile,
        as_of_date=as_of_date,
        rounding_mode=rounding_mode,
        gst_on_ipft=gst_on_ipft,
        stt_nearest_rupee=stt_rupee,
        path=schedule_path,
    )
    model = TransactionCostModel(cfg)
    entry_leg = model.calculate(price=entry_notional, quantity=1.0, side=entry_side)
    exit_leg = model.calculate(price=exit_n, quantity=1.0, side=exit_side)

    avg_notional = 0.5 * (entry_notional + exit_n)
    total_inr = entry_leg.total + exit_leg.total
    total_bps = (total_inr / avg_notional) * 10_000.0
    brok_inr = entry_leg.brokerage + exit_leg.brokerage
    brok_bps = (brok_inr / avg_notional) * 10_000.0

    # Isolate statutory-only cost at brokerage=0
    stat_cfg = CostConfig.for_profile(
        "navia_intraday_equity",
        as_of_date=as_of_date,
        rounding_mode=rounding_mode,
        gst_on_ipft=gst_on_ipft,
        stt_nearest_rupee=stt_rupee,
        path=schedule_path,
    )
    stat_model = TransactionCostModel(stat_cfg)
    stat_inr = (
        stat_model.calculate(price=entry_notional, quantity=1.0, side=entry_side).total
        + stat_model.calculate(price=exit_n, quantity=1.0, side=exit_side).total
    )
    statutory_bps = (stat_inr / avg_notional) * 10_000.0

    return RoundTripCostSummary(
        profile=cfg.profile,
        as_of_date=str(as_of_date) if as_of_date is not None else None,
        effective_from=cfg.effective_from,
        side_first=entry_side,
        rounding_mode=cfg.rounding_mode,
        gst_on_ipft=cfg.gst_on_ipft,
        notional_entry=entry_notional,
        notional_exit=exit_n,
        avg_notional=avg_notional,
        entry_leg=entry_leg,
        exit_leg=exit_leg,
        total_inr=total_inr,
        total_bps=total_bps,
        statutory_bps=statutory_bps,
        brokerage_bps=brok_bps,
        unverified_fields=cfg.unverified_fields,
    )


def round_trip_cost_bps(
    notional: float,
    side_first: str | StrategyDirection = "BUY",
    profile: str = "navia_intraday_equity",
    as_of_date: str | date | datetime | None = None,
    *,
    exit_notional: float | None = None,
    rounding_mode: str = "no_rounding",
    gst_on_ipft: bool | None = None,
    stt_nearest_rupee: bool = False,
    schedule_path: str | Path | None = None,
) -> float:
    """Return total round-trip explicit cost in basis points of average notional."""
    return round_trip_cost_breakdown(
        notional=notional,
        side_first=side_first,
        profile=profile,
        as_of_date=as_of_date,
        exit_notional=exit_notional,
        rounding_mode=rounding_mode,
        gst_on_ipft=gst_on_ipft,
        stt_nearest_rupee=stt_nearest_rupee,
        schedule_path=schedule_path,
    ).total_bps


def breakeven_gross_bps(
    profile: str = "navia_intraday_equity",
    slippage_bps_per_leg: float = 0.0,
    *,
    notional: float = 100_000.0,
    side_first: str | StrategyDirection = "BUY",
    as_of_date: str | date | datetime | None = None,
    gst_on_ipft: bool | None = None,
    schedule_path: str | Path | None = None,
) -> float:
    """Minimum gross move (bps) needed to break even after fees and 2-leg slippage:

        breakeven_gross_bps = round_trip_cost_bps(profile) + 2 * slippage_bps_per_leg
    """
    slip = float(slippage_bps_per_leg)
    if not math.isfinite(slip) or slip < 0.0:
        raise ValueError(f"slippage_bps_per_leg must be finite and >= 0, got {slippage_bps_per_leg!r}")
    rt_bps = round_trip_cost_bps(
        notional=notional,
        side_first=side_first,
        profile=profile,
        as_of_date=as_of_date,
        rounding_mode="no_rounding",
        gst_on_ipft=gst_on_ipft,
        schedule_path=schedule_path,
    )
    return rt_bps + 2.0 * slip
