"""Realistic Indian equity intraday transaction cost wrapper delegating to ``core.costs``.

Deprecated as a standalone rate table: statutory charges derive strictly from
``config/costs/nse_intraday_equity_upstox.json`` via ``core.costs`` so there are
never stale duplicate rate literals. Preserves legacy ``IndianCostConfig`` and
``IndianIntradayCostModel`` signatures for existing validation callers.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import math
from typing import Any, Sequence

from core.costs import (
    BROKER_PRESETS,
    BrokerPreset,
    BrokerSchedule,
    CostModel2026,
    LiquidityTier,
    StatutorySchedule2026,
    _default_statutory_rates,
)
from validation.contracts import FrictionSensitivityScenario, IndianTransactionCostBreakdown


@dataclass(frozen=True, slots=True)
class IndianCostConfig:
    """Backward-compatible cost configuration seeded from ``core.costs`` master JSON."""

    brokerage_rate: float = field(default_factory=lambda: BROKER_PRESETS[BrokerPreset.ZERODHA_DISCOUNT].brokerage_rate)
    brokerage_cap_per_order: float = field(default_factory=lambda: BROKER_PRESETS[BrokerPreset.ZERODHA_DISCOUNT].brokerage_cap_inr)
    stt_rate_sell: float = field(default_factory=lambda: _default_statutory_rates()["stt"])
    exchange_txn_rate: float = field(default_factory=lambda: _default_statutory_rates()["exchange_txn"])
    ipft_rate: float = field(default_factory=lambda: _default_statutory_rates()["ipft"])
    gst_rate: float = field(default_factory=lambda: _default_statutory_rates()["gst"])
    gst_on_ipft: bool = field(default_factory=lambda: _default_statutory_rates()["gst_on_ipft"])
    sebi_rate: float = field(default_factory=lambda: _default_statutory_rates()["sebi"])
    stamp_duty_rate_buy: float = field(default_factory=lambda: _default_statutory_rates()["stamp_duty"])
    slippage_bps_per_side: float = 5.0
    preset: str = BrokerPreset.ZERODHA_DISCOUNT.value
    round_stt_to_rupee: bool = False


class IndianIntradayCostModel:
    """Calculates Indian equity intraday transaction charges by delegating to ``CostModel2026``."""

    def __init__(self, config: IndianCostConfig | None = None) -> None:
        self.config = config or IndianCostConfig()
        schedule = StatutorySchedule2026(
            stt_sell_rate=float(self.config.stt_rate_sell),
            exchange_txn_rate=float(self.config.exchange_txn_rate),
            ipft_rate=float(self.config.ipft_rate),
            sebi_fee_rate=float(self.config.sebi_rate),
            stamp_duty_buy_rate=float(self.config.stamp_duty_rate_buy),
            gst_rate=float(self.config.gst_rate),
            gst_on_ipft=bool(self.config.gst_on_ipft),
        )
        self._core = CostModel2026(
            preset=self.config.preset,
            liquidity_tier=LiquidityTier.NIFTY50,
            schedule=schedule,
        )
        self._core.broker = BrokerSchedule(
            preset=self._core.preset,
            brokerage_rate=float(self.config.brokerage_rate),
            brokerage_cap_inr=float(self.config.brokerage_cap_per_order),
            auto_square_off_fee_inr=self._core.broker.auto_square_off_fee_inr,
            fixed_monthly_costs_inr=self._core.broker.fixed_monthly_costs_inr,
            verified=True,
            comparison_only=False,
        )

    def calculate_round_trip(
        self,
        *,
        buy_price: float,
        sell_price: float,
        quantity: float,
        custom_slippage_bps: float | None = None,
    ) -> IndianTransactionCostBreakdown:
        """Delegate statutory + brokerage calculation to ``core.costs.CostModel2026``."""
        if buy_price <= 0 or sell_price <= 0 or quantity <= 0:
            raise ValueError("Prices and quantity must be positive")

        bd = self._core.round_trip_cost(
            entry_price=float(buy_price),
            exit_price=float(sell_price),
            quantity=float(quantity),
            direction="LONG",
            round_to_paise=True,
            round_stt_to_rupee=bool(self.config.round_stt_to_rupee),
        )

        buy_leg = bd.entry_leg
        sell_leg = bd.exit_leg
        buy_turnover = buy_leg.notional_inr
        sell_turnover = sell_leg.notional_inr
        total_turnover = buy_turnover + sell_turnover

        total_brokerage = buy_leg.brokerage_inr + sell_leg.brokerage_inr
        stt = sell_leg.stt_inr
        exchange_txn = round(
            buy_leg.exchange_txn_inr + sell_leg.exchange_txn_inr + buy_leg.ipft_inr + sell_leg.ipft_inr,
            2,
        )
        sebi_charges = round(buy_leg.sebi_fee_inr + sell_leg.sebi_fee_inr, 2)
        gst = round(buy_leg.gst_inr + sell_leg.gst_inr, 2)
        stamp_duty = buy_leg.stamp_duty_inr

        slip_bps = custom_slippage_bps if custom_slippage_bps is not None else self.config.slippage_bps_per_side
        buy_slippage = buy_turnover * (slip_bps / 10_000.0)
        sell_slippage = sell_turnover * (slip_bps / 10_000.0)
        total_slippage = buy_slippage + sell_slippage

        total_statutory = round(total_brokerage + stt + exchange_txn + gst + sebi_charges + stamp_duty, 2)
        total_friction = total_statutory + total_slippage
        effective_bps = (total_friction / (buy_turnover + 1e-9)) * 10_000.0

        return IndianTransactionCostBreakdown(
            turnover=round(total_turnover, 2),
            brokerage=round(total_brokerage, 2),
            stt=round(stt, 2),
            exchange_txn_charge=round(exchange_txn, 2),
            gst=round(gst, 2),
            sebi_charges=round(sebi_charges, 2),
            stamp_duty=round(stamp_duty, 2),
            slippage=round(total_slippage, 2),
            total_statutory_fees=round(total_statutory, 2),
            total_friction=round(total_friction, 2),
            effective_round_trip_bps=round(effective_bps, 2),
        )

    def evaluate_sensitivity_scenarios(
        self,
        trades: Sequence[Any],
    ) -> list[FrictionSensitivityScenario]:
        """Evaluate trade set across 5 friction scenarios anchored at unified explicit bps."""
        base_explicit_bps = CostModel2026(self.config.preset).explicit_round_trip_bps(notional_inr=100_000.0)
        half_exp = round(base_explicit_bps / 2.0, 4)
        scenarios_def = [
            ("ZERO_FRICTION", "Zero Friction (Pure Alpha)", 0.0, 0.0),
            ("LOW_FRICTION", "Low Friction (Navia Explicit + 2 bps/leg)", round(CostModel2026(BrokerPreset.NAVIA_ZERO).explicit_round_trip_bps(notional_inr=100_000.0) / 2.0, 4), 2.0),
            ("VERIFIED_BASE_CASE", "Verified Base Case (Unified Schedule + 5 bps/leg)", half_exp, 5.0),
            ("MODERATE_FRICTION", "Moderate Friction (Unified + 7.5 bps/leg)", half_exp, 7.5),
            ("HIGH_FRICTION", "High Friction (Stress / Illiquidity)", half_exp + 2.0, 10.0),
        ]

        results: list[FrictionSensitivityScenario] = []

        for sid, label, fee_bps_leg, slip_bps_leg in scenarios_def:
            total_rt_bps = 2.0 * fee_bps_leg + 2.0 * slip_bps_leg
            total_net_pnl = 0.0
            wins = 0
            gross_wins = 0.0
            gross_losses = 0.0

            for trade in trades:
                if isinstance(trade, dict):
                    gross = float(trade.get("gross_pnl", trade.get("pnl_gross", 0.0)))
                    entry_p = float(trade.get("entry_price", trade.get("entry", 100.0)))
                    qty = float(trade.get("quantity", trade.get("qty", 1.0)))
                else:
                    gross = float(getattr(trade, "gross_pnl", 0.0))
                    entry_p = float(getattr(trade, "entry_price", 100.0))
                    qty = float(getattr(trade, "quantity", 1.0))
                notional = entry_p * qty

                friction = notional * (total_rt_bps / 10_000.0)
                net = gross - friction
                total_net_pnl += net

                if net > 0:
                    wins += 1
                    gross_wins += net
                else:
                    gross_losses += abs(net)

            pf = (gross_wins / gross_losses) if gross_losses > 0 else (math.inf if gross_wins > 0 else 0.0)
            exp = (total_net_pnl / len(trades)) if trades else 0.0

            results.append(
                FrictionSensitivityScenario(
                    scenario_id=sid,
                    label=label,
                    fee_bps=round(fee_bps_leg, 4),
                    slippage_bps=slip_bps_leg,
                    total_round_trip_bps=round(total_rt_bps, 4),
                    net_pnl=round(total_net_pnl, 2),
                    profit_factor=round(pf, 2) if math.isfinite(pf) else None,
                    expectancy=round(exp, 2),
                    is_profitable=total_net_pnl > 0,
                )
            )

        return results
