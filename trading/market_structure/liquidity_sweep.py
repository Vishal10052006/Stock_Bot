"""Contextual Liquidity Sweep detection and SL-trap protection for intraday entries."""

from __future__ import annotations

from typing import Any, Mapping, Sequence


def _f(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        num = float(val)
        return num if num == num else None
    except (TypeError, ValueError):
        return None


def detect_liquidity_sweep_context(
    sym_candles: Sequence[Mapping[str, Any]] | None,
    *,
    lookback: int = 16,
    min_wick_ratio: float = 0.40,
) -> dict[str, Any]:
    """Detect bullish/bearish liquidity sweeps (stop-hunts & reclaim) over recent 5m bars."""
    neutral = {
        "sweep_type": "NONE",
        "sweep_level": None,
        "sweep_extreme": None,
        "wick_ratio": 0.0,
        "vol_ratio": 1.0,
        "reclaimed": False,
        "trigger_upper_wick_ratio": 0.0,
        "trigger_lower_wick_ratio": 0.0,
        "trigger_clv": 0.0,
        "context_summary": "No recent liquidity sweep detected.",
    }
    if not isinstance(sym_candles, (list, tuple)) or len(sym_candles) < 6:
        return neutral

    bars: list[tuple[float, float, float, float, float]] = []
    for raw in sym_candles[-max(8, lookback):]:
        if not isinstance(raw, Mapping):
            continue
        o = _f(raw.get("open"))
        h = _f(raw.get("high"))
        l = _f(raw.get("low"))
        c = _f(raw.get("close"))
        v = max(0.0, _f(raw.get("volume")) or 0.0)
        if None in (o, h, l, c) or h <= l or c <= 0:
            continue
        bars.append((o, h, l, c, v))

    if len(bars) < 6:
        return neutral

    last_o, last_h, last_l, last_c, last_v = bars[-1]
    rng = max(1e-6, last_h - last_l)
    upper_wick = (last_h - max(last_o, last_c)) / rng
    lower_wick = (min(last_o, last_c) - last_l) / rng
    clv = ((last_c - last_l) - (last_h - last_c)) / rng

    prior = bars[:-1]
    prior_high = max(b[1] for b in prior)
    prior_low = min(b[2] for b in prior)
    vols = [b[4] for b in prior if b[4] > 0]
    avg_vol = (sum(vols) / len(vols)) if vols else 0.0
    vol_ratio = (last_v / avg_vol) if avg_vol > 0 else 1.0

    # Check latest bar first, then 2-bar sweep-and-reclaim if latest bar didn't sweep alone
    bull_sweep = last_l < prior_low and last_c >= prior_low and lower_wick >= min_wick_ratio
    bear_sweep = last_h > prior_high and last_c <= prior_high and upper_wick >= min_wick_ratio

    if bull_sweep and not bear_sweep:
        return {
            "sweep_type": "BULLISH_SWEEP",
            "sweep_level": round(prior_low, 4),
            "sweep_extreme": round(last_l, 4),
            "wick_ratio": round(lower_wick, 3),
            "vol_ratio": round(vol_ratio, 2),
            "reclaimed": True,
            "trigger_upper_wick_ratio": round(upper_wick, 3),
            "trigger_lower_wick_ratio": round(lower_wick, 3),
            "trigger_clv": round(clv, 3),
            "context_summary": (
                f"Bullish liquidity sweep below {prior_low:.2f} (wick low {last_l:.2f}, "
                f"lower wick {lower_wick * 100:.0f}%, vol {vol_ratio:.2f}x) and reclaimed."
            ),
        }

    if bear_sweep and not bull_sweep:
        return {
            "sweep_type": "BEARISH_SWEEP",
            "sweep_level": round(prior_high, 4),
            "sweep_extreme": round(last_h, 4),
            "wick_ratio": round(upper_wick, 3),
            "vol_ratio": round(vol_ratio, 2),
            "reclaimed": True,
            "trigger_upper_wick_ratio": round(upper_wick, 3),
            "trigger_lower_wick_ratio": round(lower_wick, 3),
            "trigger_clv": round(clv, 3),
            "context_summary": (
                f"Bearish liquidity sweep above {prior_high:.2f} (wick high {last_h:.2f}, "
                f"upper wick {upper_wick * 100:.0f}%, vol {vol_ratio:.2f}x) and rejected."
            ),
        }

    # 2-bar sweep-and-reclaim check (bar[-2] swept, bar[-1] closed back inside)
    if len(bars) >= 7:
        p2 = bars[:-2]
        p2_high = max(b[1] for b in p2)
        p2_low = min(b[2] for b in p2)
        prev_o, prev_h, prev_l, prev_c, prev_v = bars[-2]
        prev_rng = max(1e-6, prev_h - prev_l)
        prev_uw = (prev_h - max(prev_o, prev_c)) / prev_rng
        prev_lw = (min(prev_o, prev_c) - prev_l) / prev_rng
        if prev_l < p2_low and last_c > p2_low and last_c > last_o and prev_lw >= 0.35:
            return {
                "sweep_type": "BULLISH_SWEEP",
                "sweep_level": round(p2_low, 4),
                "sweep_extreme": round(min(prev_l, last_l), 4),
                "wick_ratio": round(prev_lw, 3),
                "vol_ratio": round(vol_ratio, 2),
                "reclaimed": True,
                "trigger_upper_wick_ratio": round(upper_wick, 3),
                "trigger_lower_wick_ratio": round(lower_wick, 3),
                "trigger_clv": round(clv, 3),
                "context_summary": (
                    f"2-bar bullish liquidity sweep below {p2_low:.2f} "
                    f"(low {min(prev_l, last_l):.2f}) followed by reclaim."
                ),
            }
        if prev_h > p2_high and last_c < p2_high and last_c < last_o and prev_uw >= 0.35:
            return {
                "sweep_type": "BEARISH_SWEEP",
                "sweep_level": round(p2_high, 4),
                "sweep_extreme": round(max(prev_h, last_h), 4),
                "wick_ratio": round(prev_uw, 3),
                "vol_ratio": round(vol_ratio, 2),
                "reclaimed": True,
                "trigger_upper_wick_ratio": round(upper_wick, 3),
                "trigger_lower_wick_ratio": round(lower_wick, 3),
                "trigger_clv": round(clv, 3),
                "context_summary": (
                    f"2-bar bearish liquidity sweep above {p2_high:.2f} "
                    f"(high {max(prev_h, last_h):.2f}) followed by rejection."
                ),
            }

    neutral["trigger_upper_wick_ratio"] = round(upper_wick, 3)
    neutral["trigger_lower_wick_ratio"] = round(lower_wick, 3)
    neutral["trigger_clv"] = round(clv, 3)
    neutral["vol_ratio"] = round(vol_ratio, 2)
    return neutral


def evaluate_liquidity_sweep_guard(
    direction: str,
    *,
    sym_candles: Sequence[Mapping[str, Any]] | None,
    stop_loss: float | None = None,
) -> tuple[bool, str | None, dict[str, Any]]:
    """Block entries trapped by an opposing liquidity sweep or weak wick-rejection bar."""
    ctx = detect_liquidity_sweep_context(sym_candles)
    dir_u = str(direction or "").strip().upper()
    sweep_type = ctx.get("sweep_type", "NONE")

    if dir_u in ("LONG", "BUY"):
        if sweep_type == "BEARISH_SWEEP":
            return False, f"Bearish liquidity sweep / bull trap above {ctx['sweep_level']:.2f} — avoid LONG", ctx
        if ctx.get("trigger_upper_wick_ratio", 0.0) >= 0.50 and ctx.get("trigger_clv", 0.0) <= 0.0:
            return False, "Heavy upper-wick rejection on LONG trigger (liquidity sweep risk)", ctx
        if sweep_type == "BULLISH_SWEEP":
            lvl = _f(ctx.get("sweep_level"))
            if stop_loss is not None and lvl is not None and stop_loss > lvl * 1.0005:
                return False, f"LONG SL ({stop_loss:.2f}) sits above swept liquidity ({lvl:.2f}) — vulnerable to re-sweep", ctx
            ctx["aligned_sweep"] = True
            return True, None, ctx

    elif dir_u in ("SHORT", "SELL"):
        if sweep_type == "BULLISH_SWEEP":
            return False, f"Bullish liquidity sweep / bear trap below {ctx['sweep_level']:.2f} — avoid SHORT", ctx
        if ctx.get("trigger_lower_wick_ratio", 0.0) >= 0.50 and ctx.get("trigger_clv", 0.0) >= 0.0:
            return False, "Heavy lower-wick rejection on SHORT trigger (liquidity sweep risk)", ctx
        if sweep_type == "BEARISH_SWEEP":
            lvl = _f(ctx.get("sweep_level"))
            if stop_loss is not None and lvl is not None and stop_loss < lvl * 0.9995:
                return False, f"SHORT SL ({stop_loss:.2f}) sits below swept liquidity ({lvl:.2f}) — vulnerable to re-sweep", ctx
            ctx["aligned_sweep"] = True
            return True, None, ctx

    return True, None, ctx
