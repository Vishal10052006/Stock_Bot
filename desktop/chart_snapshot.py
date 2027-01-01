"""Renders clean TradingView-style candlestick chart PNGs with SL/Target zones for Telegram proof."""

from __future__ import annotations

from io import BytesIO
from typing import Any, Mapping, Sequence


def _to_float(val: Any) -> float | None:
    if val is None or isinstance(val, bool):
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return None
    return num


def _load_font(size: int):
    from PIL import ImageFont

    for path in (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    ):
        try:
            return ImageFont.truetype(path, size)
        except Exception:
            continue
    return ImageFont.load_default()


def render_trade_setup_chart_png(
    symbol: str,
    candles: Sequence[Mapping[str, Any]],
    *,
    direction: str,
    entry: float | None = None,
    stop_loss: float | None = None,
    target_1: float | None = None,
    target_2: float | None = None,
    current_price: float | None = None,
    status: str = "CONFIRMED SETUP",
    timeframe: str = "5m",
    max_candles: int = 55,
) -> bytes | None:
    """Render a crisp candlestick chart PNG with shaded SL/Target boxes."""
    try:
        from PIL import Image, ImageDraw
    except Exception:
        return None

    parsed: list[dict[str, float]] = []
    for raw in candles[-max_candles:]:
        if not isinstance(raw, Mapping):
            continue
        o = _to_float(raw.get("open"))
        h = _to_float(raw.get("high"))
        l = _to_float(raw.get("low"))
        c = _to_float(raw.get("close"))
        if o is None or h is None or l is None or c is None:
            continue
        parsed.append(
            {
                "open": o,
                "high": h,
                "low": l,
                "close": c,
                "volume": _to_float(raw.get("volume")) or 0.0,
                "vwap": _to_float(raw.get("vwap")) or 0.0,
                "ts": str(raw.get("timestamp") or ""),
            }
        )

    if len(parsed) < 2:
        return None

    width, height = 1200, 680
    pad_left, pad_right = 24, 118
    pad_top, pad_bottom = 66, 46
    vol_height = 88
    chart_w = width - pad_left - pad_right
    chart_h = height - pad_top - pad_bottom - vol_height - 10
    vol_top = pad_top + chart_h + 10

    prices: list[float] = []
    for bar in parsed:
        prices.extend([bar["high"], bar["low"]])
    for lvl in (entry, stop_loss, target_1, target_2, current_price):
        if lvl is not None and lvl > 0:
            prices.append(float(lvl))

    p_min = min(prices)
    p_max = max(prices)
    p_span = max(0.05, p_max - p_min)
    p_min -= p_span * 0.08
    p_max += p_span * 0.08
    p_span = p_max - p_min

    def y_of(price: float) -> int:
        ratio = (p_max - price) / p_span
        return int(round(pad_top + ratio * chart_h))

    img = Image.new("RGBA", (width, height), (255, 255, 255, 255))
    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    ov_draw = ImageDraw.Draw(overlay)

    font_title = _load_font(20)
    font_sub = _load_font(14)
    font_axis = _load_font(13)
    font_tag = _load_font(12)

    # Header bar
    draw.rectangle([(0, 0), (width, 52)], fill=(248, 250, 252, 255))
    draw.line([(0, 52), (width, 52)], fill=(226, 232, 240, 255), width=1)
    ltp = current_price if (current_price is not None and current_price > 0) else parsed[-1]["close"]
    dir_upper = direction.strip().upper()
    dir_color = (22, 163, 74, 255) if dir_upper in ("LONG", "BUY") else (220, 38, 38, 255)
    draw.text((pad_left, 14), f"{symbol} · {timeframe} · NSE", fill=(15, 23, 42, 255), font=font_title)
    draw.text((290, 16), f"LTP ₹{ltp:,.2f}", fill=(30, 41, 59, 255), font=font_sub)
    draw.text((440, 16), f"{dir_upper} · {status}", fill=dir_color, font=font_sub)

    # Subtle grid lines + right Y-axis labels
    chart_right = width - pad_right
    for i in range(6):
        frac = i / 5.0
        gy = int(round(pad_top + frac * chart_h))
        gp = p_max - frac * p_span
        draw.line([(pad_left, gy), (chart_right, gy)], fill=(241, 245, 249, 255), width=1)
        draw.text((chart_right + 8, gy - 8), f"{gp:,.2f}", fill=(100, 116, 139, 255), font=font_axis)

    draw.line([(chart_right, pad_top), (chart_right, pad_top + chart_h + vol_height + 10)], fill=(203, 213, 225, 255), width=1)

    # Reserve right ~24% of chart width for the Risk/Reward projection box (just like TradingView/Groww)
    candle_area_w = int(chart_w * 0.74)
    n = len(parsed)
    step_x = candle_area_w / max(1, n)
    body_w = max(4, min(12, int(step_x * 0.62)))

    # Shaded Risk/Reward boxes from last candle to chart_right
    box_x0 = int(round(pad_left + (n - 1) * step_x))
    box_x1 = chart_right - 4
    if entry and stop_loss:
        y_ent = y_of(entry)
        y_sl = y_of(stop_loss)
        ov_draw.rectangle(
            [(box_x0, min(y_ent, y_sl)), (box_x1, max(y_ent, y_sl))],
            fill=(239, 68, 68, 52),
            outline=(220, 38, 38, 170),
            width=1,
        )
        if target_1:
            y_t1 = y_of(target_1)
            ov_draw.rectangle(
                [(box_x0, min(y_ent, y_t1)), (box_x1, max(y_ent, y_t1))],
                fill=(16, 185, 129, 58),
                outline=(5, 150, 105, 170),
                width=1,
            )
        if target_2:
            y_t2 = y_of(target_2)
            t2_top = min(y_of(target_1) if target_1 else y_ent, y_t2)
            t2_bot = max(y_of(target_1) if target_1 else y_ent, y_t2)
            ov_draw.rectangle(
                [(box_x0, t2_top), (box_x1, t2_bot)],
                fill=(16, 185, 129, 32),
                outline=(5, 150, 105, 120),
                width=1,
            )

    img = Image.alpha_composite(img, overlay)
    draw = ImageDraw.Draw(img)

    # Volume bars
    max_vol = max((b["volume"] for b in parsed), default=1.0) or 1.0
    for idx, bar in enumerate(parsed):
        cx = int(round(pad_left + (idx + 0.5) * step_x))
        is_up = bar["close"] >= bar["open"]
        v_col = (134, 239, 172, 220) if is_up else (252, 165, 165, 220)
        vh = int(round((bar["volume"] / max_vol) * (vol_height - 6)))
        if vh > 0:
            draw.rectangle(
                [(cx - body_w // 2, vol_top + vol_height - vh), (cx + body_w // 2, vol_top + vol_height)],
                fill=v_col,
            )

    # VWAP line
    vwap_pts = []
    for idx, bar in enumerate(parsed):
        if bar["vwap"] > 0:
            cx = int(round(pad_left + (idx + 0.5) * step_x))
            vwap_pts.append((cx, y_of(bar["vwap"])))
    if len(vwap_pts) >= 2:
        draw.line(vwap_pts, fill=(59, 130, 246, 200), width=2)

    # Candlesticks
    for idx, bar in enumerate(parsed):
        cx = int(round(pad_left + (idx + 0.5) * step_x))
        is_up = bar["close"] >= bar["open"]
        c_col = (22, 163, 74, 255) if is_up else (220, 38, 38, 255)
        yh = y_of(bar["high"])
        yl = y_of(bar["low"])
        yo = y_of(bar["open"])
        yc = y_of(bar["close"])
        draw.line([(cx, yh), (cx, yl)], fill=c_col, width=1)
        top_b = min(yo, yc)
        bot_b = max(yo, yc)
        if bot_b - top_b < 2:
            bot_b = top_b + 2
        draw.rectangle([(cx - body_w // 2, top_b), (cx + body_w // 2, bot_b)], fill=c_col)

    # Price level tags on the right axis
    def draw_level_tag(price_val: float | None, label: str, bg: tuple[int, int, int, int]) -> None:
        if price_val is None or price_val <= 0:
            return
        ly = y_of(price_val)
        draw.line([(box_x0, ly), (chart_right, ly)], fill=bg, width=1)
        draw.rectangle([(chart_right + 2, ly - 10), (width - 4, ly + 10)], fill=bg)
        draw.text((chart_right + 6, ly - 7), f"{label} {price_val:.2f}", fill=(255, 255, 255, 255), font=font_tag)

    draw_level_tag(stop_loss, "SL", (220, 38, 38, 255))
    draw_level_tag(entry, "ENT", (51, 65, 85, 255))
    draw_level_tag(target_1, "T1", (5, 150, 105, 255))
    draw_level_tag(target_2, "T2", (16, 185, 129, 255))

    # Box labels
    if entry and target_1:
        draw.text((box_x0 + 8, y_of(target_1) + 4), "Target 1", fill=(6, 95, 70, 255), font=font_tag)
    if entry and target_2:
        draw.text((box_x0 + 95, y_of(target_2) + 4), "Target 2", fill=(6, 95, 70, 255), font=font_tag)

    # X-axis timestamps (start, mid, latest)
    for idx in (0, n // 2, n - 1):
        ts_raw = parsed[idx]["ts"]
        if "T" in ts_raw:
            hhmm = ts_raw.split("T", 1)[1][:5]
            cx = int(round(pad_left + (idx + 0.5) * step_x))
            draw.text((cx - 16, height - 28), hhmm, fill=(100, 116, 139, 255), font=font_axis)

    out = BytesIO()
    img.convert("RGB").save(out, format="PNG", optimize=True)
    return out.getvalue()
