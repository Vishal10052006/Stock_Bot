"""Causal order-flow analysis (Lee-Ready tick-rule delta & 5m CLV volume delta + absorption detection)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Sequence


@dataclass(frozen=True, slots=True)
class OrderFlowSnapshot:
    """Point-in-time order-flow pressure & absorption assessment."""

    source: str  # "TICK_RULE" | "CANDLE_CLV" | "UNAVAILABLE"
    delta_volume: float
    total_volume: float
    imbalance_ratio: float  # [-1.0, +1.0]
    last_bar_pressure: float  # [-1.0, +1.0]
    absorption_detected: bool
    bias: str  # "BUY_PRESSURE" | "SELL_PRESSURE" | "NEUTRAL"
    reason: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "delta_volume": round(self.delta_volume, 2),
            "total_volume": round(self.total_volume, 2),
            "imbalance_ratio": round(self.imbalance_ratio, 4),
            "imbalance_pct": round(self.imbalance_ratio * 100.0, 1),
            "last_bar_pressure": round(self.last_bar_pressure, 4),
            "absorption_detected": self.absorption_detected,
            "bias": self.bias,
            "reason": self.reason,
        }


def _to_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def compute_tick_order_flow(ticks: Sequence[Mapping[str, Any]] | None) -> OrderFlowSnapshot | None:
    """Compute Lee-Ready tick-rule volume delta and imbalance from sequential ticks."""
    if not isinstance(ticks, (list, tuple)) or len(ticks) < 5:
        return None

    prev_px: float | None = None
    last_sign = 0
    buy_vol = 0.0
    sell_vol = 0.0

    for tk in ticks:
        if not isinstance(tk, Mapping):
            continue
        px = _to_float(tk.get("price") or tk.get("ltp"))
        vol = _to_float(tk.get("volume") or tk.get("qty") or tk.get("last_traded_qty")) or 0.0
        if px is None or px <= 0 or vol < 0:
            continue
        if prev_px is not None:
            if px > prev_px:
                last_sign = 1
            elif px < prev_px:
                last_sign = -1
        if last_sign > 0:
            buy_vol += vol
        elif last_sign < 0:
            sell_vol += vol
        prev_px = px

    total = buy_vol + sell_vol
    if total <= 0:
        return None

    delta = buy_vol - sell_vol
    imb = max(-1.0, min(1.0, delta / total))
    bias = "BUY_PRESSURE" if imb >= 0.12 else ("SELL_PRESSURE" if imb <= -0.12 else "NEUTRAL")
    return OrderFlowSnapshot(
        source="TICK_RULE",
        delta_volume=delta,
        total_volume=total,
        imbalance_ratio=imb,
        last_bar_pressure=imb,
        absorption_detected=False,
        bias=bias,
    )


def compute_candle_order_flow(
    candles: Sequence[Mapping[str, Any]] | None,
    *,
    lookback: int = 5,
) -> OrderFlowSnapshot:
    """Compute causal Close-Location Value (CLV) volume delta & wick-absorption over recent candles."""
    if not isinstance(candles, (list, tuple)) or len(candles) < 2:
        return OrderFlowSnapshot(
            source="UNAVAILABLE",
            delta_volume=0.0,
            total_volume=0.0,
            imbalance_ratio=0.0,
            last_bar_pressure=0.0,
            absorption_detected=False,
            bias="NEUTRAL",
        )

    window = candles[-max(2, lookback):]
    delta_sum = 0.0
    vol_sum = 0.0
    last_clv = 0.0
    parsed_bars: list[tuple[float, float, float, float, float]] = []

    for bar in window:
        if not isinstance(bar, Mapping):
            continue
        o = _to_float(bar.get("open"))
        h = _to_float(bar.get("high"))
        l = _to_float(bar.get("low"))
        c = _to_float(bar.get("close"))
        v = _to_float(bar.get("volume")) or 1.0
        if None in (o, h, l, c) or c <= 0:
            continue
        v = max(1.0, v)
        rng = h - l
        clv = (((c - l) - (h - c)) / rng) if rng > 1e-9 else (1.0 if c > o else (-1.0 if c < o else 0.0))
        clv = max(-1.0, min(1.0, clv))
        delta_sum += clv * v
        vol_sum += v
        last_clv = clv
        parsed_bars.append((o, h, l, c, v))

    if vol_sum <= 0 or not parsed_bars:
        return OrderFlowSnapshot(
            source="UNAVAILABLE",
            delta_volume=0.0,
            total_volume=0.0,
            imbalance_ratio=0.0,
            last_bar_pressure=0.0,
            absorption_detected=False,
            bias="NEUTRAL",
        )

    imb = max(-1.0, min(1.0, delta_sum / vol_sum))
    # Absorption check: price pushes up/down on last bar but closes heavily against the move
    lo, lh, ll, lc, _lv = parsed_bars[-1]
    absorption = (lc >= lo and last_clv <= -0.35) or (lc <= lo and last_clv >= 0.35)
    bias = "BUY_PRESSURE" if imb >= 0.12 else ("SELL_PRESSURE" if imb <= -0.12 else "NEUTRAL")
    return OrderFlowSnapshot(
        source="CANDLE_CLV",
        delta_volume=delta_sum,
        total_volume=vol_sum,
        imbalance_ratio=imb,
        last_bar_pressure=last_clv,
        absorption_detected=absorption,
        bias=bias,
    )


def evaluate_order_flow_alignment(
    direction: str,
    *,
    sym_candles: Sequence[Mapping[str, Any]] | None = None,
    ticks: Sequence[Mapping[str, Any]] | None = None,
    min_adverse_imbalance: float = 0.22,
    min_adverse_bar_pressure: float = 0.35,
) -> tuple[bool, str | None, OrderFlowSnapshot]:
    """Validate that order flow does not show heavy adverse absorption or opposing volume delta."""
    tick_flow = compute_tick_order_flow(ticks)
    candle_flow = compute_candle_order_flow(sym_candles)
    flow = tick_flow if tick_flow is not None else candle_flow

    if flow.source == "UNAVAILABLE":
        return True, None, flow

    d = direction.strip().upper()
    if d in ("LONG", "BUY"):
        if candle_flow.source != "UNAVAILABLE" and candle_flow.last_bar_pressure <= -min_adverse_bar_pressure:
            return False, f"Order-flow selling absorption on trigger bar (CLV {candle_flow.last_bar_pressure:+.2f})", flow
        if flow.imbalance_ratio <= -min_adverse_imbalance:
            return False, f"Negative order-flow delta ({flow.imbalance_ratio * 100:+.1f}%) opposes LONG", flow
    elif d in ("SHORT", "SELL"):
        if candle_flow.source != "UNAVAILABLE" and candle_flow.last_bar_pressure >= min_adverse_bar_pressure:
            return False, f"Order-flow buying absorption on trigger bar (CLV {candle_flow.last_bar_pressure:+.2f})", flow
        if flow.imbalance_ratio >= min_adverse_imbalance:
            return False, f"Positive order-flow delta ({flow.imbalance_ratio * 100:+.1f}%) opposes SHORT", flow

    return True, None, flow
