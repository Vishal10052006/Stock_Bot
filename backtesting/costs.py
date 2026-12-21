"""Configurable and realistic NSE intraday transaction-cost model.

Supports:
1. Legacy symmetric bps mode (``mode="legacy_bps"``, default for ``CostConfig()``)
   for exact backward-compatible reproduction of historical runs.
2. Side-aware NSE intraday equity mode (``mode="nse_intraday"``), loaded from
   versioned JSON schedules such as ``config/costs/nse_intraday_equity_upstox.json``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal, ROUND_HALF_UP
import json
import logging
import math
from pathlib import Path
from typing import Any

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


def round_paise(value: float) -> float:
    """Round an INR amount to 2 decimal places (paise) using ROUND_HALF_UP."""
    if not math.isfinite(float(value)):
        raise ValueError("monetary amount must be finite")
    # Convert via Decimal(str(round(value, 10))) to avoid binary float artifacts.
    quantized = Decimal(str(round(float(value), 10))).quantize(
        _PAISE,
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
    """Configurable transaction-cost assumptions.

    When ``mode == "legacy_bps"`` (default), uses symmetric bps rates on
    notional for exact backward compatibility.
    When ``mode == "nse_intraday"``, uses side-aware fractional rates with
    per-order brokerage cap, GST on (brokerage + exchange_txn + sebi + ipft),
    and paise rounding.
    """

    brokerage_bps: float = 0.0
    exchange_txn_bps: float = 0.0
    stt_bps: float = 0.0
    gst_bps: float = 0.0
    sebi_bps: float = 0.0
    stamp_duty_bps: float = 0.0

    mode: str = "legacy_bps"
    config_id: str = "legacy_bps"
    brokerage_rate: float = 0.0
    brokerage_cap_per_order: float = 0.0
    stt_rate_sell: float = 0.0
    exchange_txn_rate: float = 0.0
    sebi_rate: float = 0.0
    ipft_rate: float = 0.0
    stamp_duty_rate_buy: float = 0.0
    gst_rate: float = 0.0
    round_to_paise: bool = False
    unverified_fields: tuple[str, ...] = field(default=())

    def __post_init__(self) -> None:
        if self.mode not in {"legacy_bps", "nse_intraday"}:
            raise ValueError(f"unsupported CostConfig mode: {self.mode!r}")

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
        )

    @classmethod
    def from_json(cls, path: str | Path) -> "CostConfig":
        """Load and validate a versioned NSE intraday cost schedule JSON."""
        config_path = Path(path)
        payload = json.loads(config_path.read_text(encoding="utf-8"))
        unverified = validate_cost_config_payload(payload)
        if unverified:
            logger.warning(
                "UNVERIFIED cost rate(s) in %s: %s",
                config_path,
                ", ".join(unverified),
            )

        charges = payload["charges"]

        def _rate(key: str) -> float:
            raw = charges[key]["value"]
            return 0.0 if raw == "UNVERIFIED" else float(raw)

        cap_entry = charges["brokerage"].get("cap_per_order")
        if cap_entry is not None:
            raw_cap = cap_entry["value"]
            cap_val = 0.0 if raw_cap == "UNVERIFIED" else float(raw_cap)
        else:
            cap_val = float("inf")

        return cls(
            mode="nse_intraday",
            config_id=str(payload["config_id"]),
            brokerage_rate=_rate("brokerage"),
            brokerage_cap_per_order=cap_val,
            stt_rate_sell=_rate("stt"),
            exchange_txn_rate=_rate("exchange_txn"),
            sebi_rate=_rate("sebi"),
            ipft_rate=_rate("ipft"),
            stamp_duty_rate_buy=_rate("stamp_duty"),
            gst_rate=_rate("gst"),
            round_to_paise=True,
            unverified_fields=unverified,
        )

    @classmethod
    def nse_intraday_upstox(cls) -> "CostConfig":
        """Load the default versioned Upstox NSE equity intraday cost config."""
        return cls.from_json(_DEFAULT_UPSTOX_CONFIG_PATH)

    @classmethod
    def from_2026_preset(cls, preset: str = "zerodha_discount") -> "CostConfig":
        """Construct a CostConfig from core.costs 2026 NSE Equity Intraday presets."""
        from core.costs import BROKER_PRESETS, BrokerPreset, StatutorySchedule2026

        broker = BROKER_PRESETS[BrokerPreset(preset)]
        stat = StatutorySchedule2026()
        return cls(
            mode="nse_intraday",
            config_id=f"nse_2026_{broker.preset.value}",
            brokerage_rate=broker.brokerage_rate,
            brokerage_cap_per_order=broker.brokerage_cap_inr,
            stt_rate_sell=stat.stt_sell_rate,
            exchange_txn_rate=stat.exchange_txn_rate,
            sebi_rate=stat.sebi_fee_rate,
            ipft_rate=0.0,
            stamp_duty_rate_buy=stat.stamp_duty_buy_rate,
            gst_rate=stat.gst_rate,
            round_to_paise=True,
            unverified_fields=(),
        )


def load_cost_config(path: str | Path | None = None) -> CostConfig:
    """Load a CostConfig from JSON, defaulting to Upstox NSE intraday."""
    if path is None:
        return CostConfig.nse_intraday_upstox()
    return CostConfig.from_json(path)


@dataclass(frozen=True, slots=True)
class CostBreakdown:
    """Auditable cost calculation."""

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
        raw = (
            self.brokerage
            + self.exchange_transaction
            + self.stt
            + self.gst
            + self.sebi
            + self.ipft
            + self.stamp_duty
        )
        return raw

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
        rounder = round_paise if self.config.round_to_paise else (lambda v: float(v))

        raw_brokerage = notional * self.config.brokerage_rate
        if self.config.brokerage_cap_per_order > 0:
            raw_brokerage = min(self.config.brokerage_cap_per_order, raw_brokerage)
        brokerage = rounder(raw_brokerage)

        exchange_transaction = rounder(notional * self.config.exchange_txn_rate)
        sebi = rounder(notional * self.config.sebi_rate)
        ipft = rounder(notional * self.config.ipft_rate)

        stt = rounder(notional * self.config.stt_rate_sell) if order_side == "SELL" else 0.0
        stamp_duty = (
            rounder(notional * self.config.stamp_duty_rate_buy)
            if order_side == "BUY"
            else 0.0
        )

        taxable_services = brokerage + exchange_transaction + sebi + ipft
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
