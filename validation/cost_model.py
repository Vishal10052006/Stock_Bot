"""Realistic Indian equity intraday transaction cost and friction calculator.

Models statutory charges and slippage with institutional precision for NSE cash equity:
1. Brokerage: 0.03% capped at ₹20 per executed order (discount broker standard)
2. STT (Securities Transaction Tax): 0.025% applied on sell turnover only
3. Exchange Transaction Charges: NSE 0.00297% (0.297 bps)
4. GST (Goods & Services Tax): 18% on (Brokerage + Exchange Charges + SEBI Charges)
5. SEBI Turnover Charges: ₹10 per crore (0.0001% = 0.01 bps)
6. Stamp Duty: 0.003% (0.3 bps) on buy turnover only
7. Slippage: Directional execution impact (configurable, default 5.0 bps per side = 10.0 bps round-trip)

Total round-trip friction in the verified base case averages ~14.0 bps.
"""

from __future__ import annotations

from dataclasses import dataclass
import math

from validation.contracts import FrictionSensitivityScenario, IndianTransactionCostBreakdown


@dataclass(frozen=True, slots=True)
class IndianCostConfig:
    """Configurable statutory and execution cost parameters."""

    brokerage_rate: float = 0.0003       # 0.03%
    brokerage_cap_per_order: float = 20.0  # ₹20 max per order
    stt_rate_sell: float = 0.00025       # 0.025% on sell turnover
    exchange_txn_rate: float = 0.0000297  # 0.00297% on both sides
    gst_rate: float = 0.18               # 18% on (Brokerage + Exchange + SEBI)
    sebi_rate: float = 0.000001          # ₹10 per crore (0.0001%)
    stamp_duty_rate_buy: float = 0.00003 # 0.003% on buy turnover
    slippage_bps_per_side: float = 5.0   # 5.0 bps per side = 10.0 bps round-trip


class IndianIntradayCostModel:
    """Calculates granular Indian equity intraday transaction charges."""

    def __init__(self, config: IndianCostConfig | None = None) -> None:
        self.config = config or IndianCostConfig()

    def calculate_round_trip(
        self,
        *,
        buy_price: float,
        sell_price: float,
        quantity: float,
        custom_slippage_bps: float | None = None,
    ) -> IndianTransactionCostBreakdown:
        """Calculate complete statutory charges and slippage for one round-trip trade."""
        if buy_price <= 0 or sell_price <= 0 or quantity <= 0:
            raise ValueError("Prices and quantity must be positive")

        buy_turnover = buy_price * quantity
        sell_turnover = sell_price * quantity
        total_turnover = buy_turnover + sell_turnover

        # 1. Brokerage (capped at ₹20 per leg)
        buy_brokerage = min(self.config.brokerage_cap_per_order, buy_turnover * self.config.brokerage_rate)
        sell_brokerage = min(self.config.brokerage_cap_per_order, sell_turnover * self.config.brokerage_rate)
        total_brokerage = buy_brokerage + sell_brokerage

        # 2. STT (0.025% on sell side for intraday equity)
        stt = round(sell_turnover * self.config.stt_rate_sell, 2)

        # 3. Exchange transaction charges (0.00297% on both sides)
        exchange_txn = total_turnover * self.config.exchange_txn_rate

        # 4. SEBI charges (₹10 per crore)
        sebi_charges = total_turnover * self.config.sebi_rate

        # 5. GST (18% on Brokerage + Exchange Txn + SEBI)
        gst = (total_brokerage + exchange_txn + sebi_charges) * self.config.gst_rate

        # 6. Stamp Duty (0.003% on buy side)
        stamp_duty = round(buy_turnover * self.config.stamp_duty_rate_buy, 2)

        # 7. Slippage
        slip_bps = custom_slippage_bps if custom_slippage_bps is not None else self.config.slippage_bps_per_side
        buy_slippage = buy_turnover * (slip_bps / 10_000.0)
        sell_slippage = sell_turnover * (slip_bps / 10_000.0)
        total_slippage = buy_slippage + sell_slippage

        total_statutory = total_brokerage + stt + exchange_txn + gst + sebi_charges + stamp_duty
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
        """Evaluate trade set across 5 standardized research friction scenarios."""
        scenarios_def = [
            ("ZERO_FRICTION", "Zero Friction (Pure Alpha)", 0.0, 0.0),
            ("LOW_FRICTION", "Low Friction (Maker / Institutional)", 1.0, 2.0),
            ("VERIFIED_BASE_CASE", "Verified Base Case (Current Standard)", 2.0, 5.0),
            ("MODERATE_FRICTION", "Moderate Friction (Adverse Execution)", 3.0, 7.5),
            ("HIGH_FRICTION", "High Friction (Stress / Illiquidity)", 5.0, 10.0),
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
                    fee_bps=fee_bps_leg,
                    slippage_bps=slip_bps_leg,
                    total_round_trip_bps=total_rt_bps,
                    net_pnl=round(total_net_pnl, 2),
                    profit_factor=round(pf, 2) if math.isfinite(pf) else None,
                    expectancy=round(exp, 2),
                    is_profitable=total_net_pnl > 0,
                )
            )

        return results
