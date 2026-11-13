"""Render high-fidelity PNG screenshots of the upgraded Stock Scanner dashboard.

Produces:
1. docs/screenshots/stock_scanner_dashboard.png: Full executive scanner overview.
2. docs/screenshots/stock_decision_card_detail.png: Detailed decision card view.
"""

from __future__ import annotations

import math
from pathlib import Path
import cairo


def hex_to_rgb(hex_code: str) -> tuple[float, float, float]:
    hex_code = hex_code.lstrip("#")
    return tuple(int(hex_code[i:i+2], 16) / 255.0 for i in (0, 2, 4))


def draw_rounded_rect(ctx: cairo.Context, x: float, y: float, w: float, h: float, r: float) -> None:
    ctx.new_sub_path()
    ctx.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    ctx.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    ctx.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    ctx.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    ctx.close_path()


def render_dashboard_overview(output_path: Path) -> None:
    width = 1200
    height = 980
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, width, height)
    ctx = cairo.Context(surface)

    # 1. Background
    ctx.set_source_rgb(*hex_to_rgb("#060709"))
    ctx.paint()

    # Radial gradient subtle glow in background
    radial = cairo.RadialGradient(width / 2, -100, 10, width / 2, 300, 700)
    radial.add_color_stop_rgba(0.0, 1.0, 0.84, 0.04, 0.10)
    radial.add_color_stop_rgba(0.5, 1.0, 0.23, 0.31, 0.04)
    radial.add_color_stop_rgba(1.0, 0.0, 0.0, 0.0, 0.0)
    ctx.set_source(radial)
    ctx.rectangle(0, 0, width, height)
    ctx.fill()

    # 2. Header Bar
    ctx.set_source_rgb(*hex_to_rgb("#0a0b10"))
    ctx.rectangle(0, 0, width, 68)
    ctx.fill()
    ctx.set_source_rgb(*hex_to_rgb("#1f202c"))
    ctx.set_line_width(1)
    ctx.move_to(0, 68)
    ctx.line_to(width, 68)
    ctx.stroke()

    # Brand badge dot
    ctx.set_source_rgb(*hex_to_rgb("#ffd60a"))
    ctx.arc(36, 34, 5.5, 0, 2 * math.pi)
    ctx.fill()

    # Brand Title
    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(18)
    ctx.set_source_rgb(*hex_to_rgb("#ffffff"))
    ctx.move_to(54, 34)
    ctx.show_text("STOCK_BOT ")
    ctx.set_source_rgb(*hex_to_rgb("#ffd60a"))
    ctx.show_text("Desktop · Stock Scanner")

    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
    ctx.set_font_size(11)
    ctx.set_source_rgb(*hex_to_rgb("#9ca3af"))
    ctx.move_to(54, 52)
    ctx.show_text("Explainable Intraday Trading Decisions · Observation Only")

    # Header right badges
    # Theme pill
    draw_rounded_rect(ctx, 840, 22, 160, 26, 13)
    ctx.set_source_rgba(1.0, 0.84, 0.04, 0.12)
    ctx.fill_preserve()
    ctx.set_source_rgba(1.0, 0.84, 0.04, 0.4)
    ctx.stroke()
    ctx.select_font_face("Monospace", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(10)
    ctx.set_source_rgb(*hex_to_rgb("#ffd60a"))
    ctx.move_to(850, 39)
    ctx.show_text("THEME: RED · YELLOW · BLACK")

    # Live Broker Locked
    draw_rounded_rect(ctx, 1015, 22, 155, 26, 13)
    ctx.set_source_rgba(1.0, 0.23, 0.31, 0.14)
    ctx.fill_preserve()
    ctx.set_source_rgba(1.0, 0.23, 0.31, 0.5)
    ctx.stroke()
    ctx.set_source_rgb(*hex_to_rgb("#ff3b4e"))
    ctx.move_to(1025, 39)
    ctx.show_text("LIVE BROKER: LOCKED")

    # 3. System Governance Status Banner
    draw_rounded_rect(ctx, 30, 86, 1140, 48, 8)
    ctx.set_source_rgb(*hex_to_rgb("#12131d"))
    ctx.fill_preserve()
    ctx.set_source_rgb(*hex_to_rgb("#232535"))
    ctx.stroke()

    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(11)
    ctx.set_source_rgb(*hex_to_rgb("#9ca3af"))
    ctx.move_to(48, 115)
    ctx.show_text("SYSTEM STATUS: ")
    ctx.set_source_rgb(*hex_to_rgb("#10b981"))
    ctx.show_text("READY   ")

    ctx.set_source_rgb(*hex_to_rgb("#9ca3af"))
    ctx.show_text("DECISION TIME: ")
    ctx.set_source_rgb(*hex_to_rgb("#ffffff"))
    ctx.show_text("2026-10-31 10:05:00 IST   ")

    ctx.set_source_rgb(*hex_to_rgb("#9ca3af"))
    ctx.show_text("UNIVERSE: ")
    ctx.set_source_rgb(*hex_to_rgb("#ffd60a"))
    ctx.show_text("5 Symbols Monitored")

    # Badges on banner right
    draw_rounded_rect(ctx, 890, 97, 260, 26, 6)
    ctx.set_source_rgba(0.06, 0.73, 0.51, 0.16)
    ctx.fill_preserve()
    ctx.set_source_rgba(0.06, 0.73, 0.51, 0.5)
    ctx.stroke()
    ctx.select_font_face("Monospace", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(10)
    ctx.set_source_rgb(*hex_to_rgb("#10b981"))
    ctx.move_to(905, 114)
    ctx.show_text("OBSERVATION_ONLY AUTHORITY")

    # 4. Executive Scanner Summary (6 Stat Cards)
    stat_cards = [
        ("Total Scanned", "5", "#ffffff", "Monitored Universe", "#2d2f42"),
        ("Valid Opportunities", "2", "#10b981", "Approved Setups with Edge", "#10b981"),
        ("No-Edge Symbols", "2", "#94a3b8", "Standing Aside (Neutral)", "#64748b"),
        ("Risk-Blocked", "1", "#ff3b4e", "Halted by Risk Engine", "#ff3b4e"),
        ("Stale Data", "0", "#10b981", "All Symbols Live (<300s)", "#10b981"),
        ("Virtual Orders", "2", "#ffd60a", "Simulated Paper Orders", "#ffd60a"),
    ]

    card_w = 178
    gap = 14
    start_x = 30
    card_y = 148

    for i, (title, val, val_color, sub, bar_color) in enumerate(stat_cards):
        cx = start_x + i * (card_w + gap)
        draw_rounded_rect(ctx, cx, card_y, card_w, 82, 8)
        ctx.set_source_rgb(*hex_to_rgb("#13141f"))
        ctx.fill_preserve()
        ctx.set_source_rgb(*hex_to_rgb("#232536"))
        ctx.stroke()

        # Top indicator stripe
        draw_rounded_rect(ctx, cx, card_y, card_w, 3, 2)
        ctx.set_source_rgb(*hex_to_rgb(bar_color))
        ctx.fill()

        # Label
        ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        ctx.set_font_size(10)
        ctx.set_source_rgb(*hex_to_rgb("#9ca3af"))
        ctx.move_to(cx + 12, card_y + 22)
        ctx.show_text(title.upper())

        # Value
        ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        ctx.set_font_size(24)
        ctx.set_source_rgb(*hex_to_rgb(val_color))
        ctx.move_to(cx + 12, card_y + 54)
        ctx.show_text(val)

        # Subtitle
        ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
        ctx.set_font_size(9.5)
        ctx.set_source_rgb(*hex_to_rgb("#9ca3af"))
        ctx.move_to(cx + 12, card_y + 72)
        ctx.show_text(sub)

    # 5. Stock Decision Card: RELIANCE (Valid Opportunity)
    card_y2 = 246
    draw_rounded_rect(ctx, 30, card_y2, 1140, 345, 12)
    ctx.set_source_rgb(*hex_to_rgb("#11121c"))
    ctx.fill_preserve()
    ctx.set_source_rgb(*hex_to_rgb("#26283b"))
    ctx.stroke()

    # Symbol title & company name
    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(20)
    ctx.set_source_rgb(*hex_to_rgb("#ffffff"))
    ctx.move_to(50, card_y2 + 32)
    ctx.show_text("RELIANCE")

    # NSE Pill
    draw_rounded_rect(ctx, 168, card_y2 + 16, 42, 20, 4)
    ctx.set_source_rgb(*hex_to_rgb("#1e202f"))
    ctx.fill()
    ctx.set_font_size(9)
    ctx.set_source_rgb(*hex_to_rgb("#9ca3af"))
    ctx.move_to(176, card_y2 + 30)
    ctx.show_text("NSE")

    # Regime Pill
    draw_rounded_rect(ctx, 220, card_y2 + 16, 96, 20, 4)
    ctx.set_source_rgb(*hex_to_rgb("#1e202f"))
    ctx.fill()
    ctx.set_font_size(9)
    ctx.set_source_rgb(*hex_to_rgb("#ffd60a"))
    ctx.move_to(228, card_y2 + 30)
    ctx.show_text("TREND_UP")

    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
    ctx.set_font_size(12)
    ctx.set_source_rgb(*hex_to_rgb("#9ca3af"))
    ctx.move_to(50, card_y2 + 50)
    ctx.show_text("Reliance Industries Ltd · Energy & Conglomerate")

    # Price and Live Badge (Right side of card header)
    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(22)
    ctx.set_source_rgb(*hex_to_rgb("#ffffff"))
    ctx.move_to(980, card_y2 + 32)
    ctx.show_text("₹2,500.00")

    # Live badge
    draw_rounded_rect(ctx, 980, card_y2 + 40, 155, 20, 4)
    ctx.set_source_rgba(0.06, 0.73, 0.51, 0.16)
    ctx.fill_preserve()
    ctx.set_source_rgba(0.06, 0.73, 0.51, 0.5)
    ctx.stroke()
    ctx.select_font_face("Monospace", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(9.5)
    ctx.set_source_rgb(*hex_to_rgb("#10b981"))
    ctx.move_to(988, card_y2 + 54)
    ctx.show_text("● LIVE FRESH (15s ago)")

    # Separator line
    ctx.set_source_rgb(*hex_to_rgb("#1d1f2e"))
    ctx.move_to(50, card_y2 + 68)
    ctx.line_to(1120, card_y2 + 68)
    ctx.stroke()

    # Human-Readable Decision Explanation Box
    draw_rounded_rect(ctx, 50, card_y2 + 78, 1070, 52, 6)
    ctx.set_source_rgba(0.06, 0.73, 0.51, 0.08)
    ctx.fill_preserve()
    ctx.set_source_rgb(*hex_to_rgb("#10b981"))
    ctx.set_line_width(1)
    ctx.stroke()

    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(10.5)
    ctx.set_source_rgb(*hex_to_rgb("#10b981"))
    ctx.move_to(64, card_y2 + 96)
    ctx.show_text("💡 DECISION EXPLANATION & OPERATIONAL RATIONALE")

    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
    ctx.set_font_size(11)
    ctx.set_source_rgb(*hex_to_rgb("#e2e8f0"))
    ctx.move_to(64, card_y2 + 116)
    ctx.show_text("Bullish predictive advantage identified (68.0% model probability). Strategy generated a valid BUY trade plan meeting entry and momentum criteria. Virtual paper order simulated and filled at reference price (in-memory execution). System is restricted to observation.")

    # 4-Pillar Decision Grid
    cells = [
        ("MODEL PREDICTION", "↑ LONG (Bullish Advantage)", "#10b981"),
        ("MODEL CONFIDENCE", "78.5% Confidence", "#ffd60a"),
        ("STRATEGY STATUS", "BUY SETUP (Long Entry)", "#10b981"),
        ("RISK APPROVAL", "✓ APPROVED (Within Limits)", "#10b981"),
    ]
    cell_w = 255
    for ci, (clabel, cval, ccol) in enumerate(cells):
        cx = 50 + ci * (cell_w + 16)
        cy = card_y2 + 140
        draw_rounded_rect(ctx, cx, cy, cell_w, 48, 6)
        ctx.set_source_rgb(*hex_to_rgb("#0b0c13"))
        ctx.fill_preserve()
        ctx.set_source_rgb(*hex_to_rgb("#1c1e2b"))
        ctx.stroke()

        ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        ctx.set_font_size(9)
        ctx.set_source_rgb(*hex_to_rgb("#9ca3af"))
        ctx.move_to(cx + 10, cy + 18)
        ctx.show_text(clabel)

        ctx.set_font_size(11)
        ctx.set_source_rgb(*hex_to_rgb(ccol))
        ctx.move_to(cx + 10, cy + 36)
        ctx.show_text(cval)

    # Probability Bar
    pbar_y = card_y2 + 198
    draw_rounded_rect(ctx, 50, pbar_y, 1070, 48, 6)
    ctx.set_source_rgb(*hex_to_rgb("#090a10"))
    ctx.fill_preserve()
    ctx.set_source_rgb(*hex_to_rgb("#1a1c27"))
    ctx.stroke()

    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(9.5)
    ctx.set_source_rgb(*hex_to_rgb("#9ca3af"))
    ctx.move_to(64, pbar_y + 16)
    ctx.show_text("PREDICTION PROBABILITIES WITH ACTUAL CLASS LABELS")
    ctx.set_source_rgb(*hex_to_rgb("#ffd60a"))
    ctx.move_to(980, pbar_y + 16)
    ctx.show_text("Signal Strength: +0.480")

    # Bar background
    draw_rounded_rect(ctx, 64, pbar_y + 22, 1042, 8, 4)
    ctx.set_source_rgb(*hex_to_rgb("#181926"))
    ctx.fill()

    # Segments: 68% green, 12% red, 20% slate
    w_long = 1042 * 0.68
    w_short = 1042 * 0.12
    w_noedge = 1042 * 0.20

    draw_rounded_rect(ctx, 64, pbar_y + 22, w_long, 8, 4)
    ctx.set_source_rgb(*hex_to_rgb("#10b981"))
    ctx.fill()

    draw_rounded_rect(ctx, 64 + w_long, pbar_y + 22, w_short, 8, 0)
    ctx.set_source_rgb(*hex_to_rgb("#ff3b4e"))
    ctx.fill()

    draw_rounded_rect(ctx, 64 + w_long + w_short, pbar_y + 22, w_noedge, 8, 4)
    ctx.set_source_rgb(*hex_to_rgb("#64748b"))
    ctx.fill()

    ctx.select_font_face("Monospace", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(9.5)
    ctx.set_source_rgb(*hex_to_rgb("#10b981"))
    ctx.move_to(64, pbar_y + 40)
    ctx.show_text("● Long Success (Bullish): 68.0%   ")
    ctx.set_source_rgb(*hex_to_rgb("#ff3b4e"))
    ctx.show_text("● Short Success (Bearish): 12.0%   ")
    ctx.set_source_rgb(*hex_to_rgb("#94a3b8"))
    ctx.show_text("● No Edge (Neutral): 20.0%")

    # Trading Plan Visualization Box
    plan_y = card_y2 + 254
    draw_rounded_rect(ctx, 50, plan_y, 1070, 75, 6)
    ctx.set_source_rgb(*hex_to_rgb("#0d0e17"))
    ctx.fill_preserve()
    ctx.set_source_rgb(*hex_to_rgb("#202334"))
    ctx.stroke()

    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(10)
    ctx.set_source_rgb(*hex_to_rgb("#ffd60a"))
    ctx.move_to(64, plan_y + 18)
    ctx.show_text("🎯 TRADING PLAN VISUALIZATION — ")
    ctx.set_source_rgb(*hex_to_rgb("#10b981"))
    ctx.show_text("✓ Approved Execution Plan (Virtual Paper Tracking)")

    plan_items = [
        ("ENTRY REFERENCE", "₹2,500.00", "#ffffff"),
        ("STOP-LOSS", "₹2,475.00 (-1.0%)", "#ff3b4e"),
        ("TARGET PRICE", "₹2,550.00 (+2.0%)", "#10b981"),
        ("RISK / REWARD", "1 : 2.00 (2.00R)", "#ffd60a"),
        ("POSITION SIZING", "Not Available", "#9ca3af"),
    ]
    pitem_w = 198
    for pi, (plabel, pval, pcol) in enumerate(plan_items):
        px = 64 + pi * (pitem_w + 12)
        py = plan_y + 26
        draw_rounded_rect(ctx, px, py, pitem_w, 40, 4)
        ctx.set_source_rgb(*hex_to_rgb("#08090f"))
        ctx.fill_preserve()
        ctx.set_source_rgb(*hex_to_rgb("#1b1c28"))
        ctx.stroke()

        ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        ctx.set_font_size(8.5)
        ctx.set_source_rgb(*hex_to_rgb("#9ca3af"))
        ctx.move_to(px + 8, py + 14)
        ctx.show_text(plabel)

        ctx.set_font_size(10.5)
        ctx.set_source_rgb(*hex_to_rgb(pcol))
        ctx.move_to(px + 8, py + 30)
        ctx.show_text(pval)

    # 6. Stock Decision Card: INFY (Risk-Blocked)
    card_y3 = 605
    draw_rounded_rect(ctx, 30, card_y3, 1140, 345, 12)
    ctx.set_source_rgb(*hex_to_rgb("#11121c"))
    ctx.fill_preserve()
    ctx.set_source_rgb(*hex_to_rgb("#26283b"))
    ctx.stroke()

    # Symbol title & company name
    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(20)
    ctx.set_source_rgb(*hex_to_rgb("#ffffff"))
    ctx.move_to(50, card_y3 + 32)
    ctx.show_text("INFY")

    # NSE Pill
    draw_rounded_rect(ctx, 115, card_y3 + 16, 42, 20, 4)
    ctx.set_source_rgb(*hex_to_rgb("#1e202f"))
    ctx.fill()
    ctx.set_font_size(9)
    ctx.set_source_rgb(*hex_to_rgb("#9ca3af"))
    ctx.move_to(123, card_y3 + 30)
    ctx.show_text("NSE")

    # Regime Pill
    draw_rounded_rect(ctx, 168, card_y3 + 16, 96, 20, 4)
    ctx.set_source_rgb(*hex_to_rgb("#1e202f"))
    ctx.fill()
    ctx.set_font_size(9)
    ctx.set_source_rgb(*hex_to_rgb("#9ca3af"))
    ctx.move_to(176, card_y3 + 30)
    ctx.show_text("RANGE_BOUND")

    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
    ctx.set_font_size(12)
    ctx.set_source_rgb(*hex_to_rgb("#9ca3af"))
    ctx.move_to(50, card_y3 + 50)
    ctx.show_text("Infosys Ltd · Information Technology Consulting")

    # Price and Live Badge (Right side of card header)
    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(22)
    ctx.set_source_rgb(*hex_to_rgb("#ffffff"))
    ctx.move_to(980, card_y3 + 32)
    ctx.show_text("₹1,850.00")

    draw_rounded_rect(ctx, 980, card_y3 + 40, 155, 20, 4)
    ctx.set_source_rgba(0.06, 0.73, 0.51, 0.16)
    ctx.fill_preserve()
    ctx.set_source_rgba(0.06, 0.73, 0.51, 0.5)
    ctx.stroke()
    ctx.select_font_face("Monospace", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(9.5)
    ctx.set_source_rgb(*hex_to_rgb("#10b981"))
    ctx.move_to(988, card_y3 + 54)
    ctx.show_text("● LIVE FRESH (20s ago)")

    # Separator line
    ctx.set_source_rgb(*hex_to_rgb("#1d1f2e"))
    ctx.move_to(50, card_y3 + 68)
    ctx.line_to(1120, card_y3 + 68)
    ctx.stroke()

    # Human-Readable Decision Explanation Box (Blocked)
    draw_rounded_rect(ctx, 50, card_y3 + 78, 1070, 52, 6)
    ctx.set_source_rgba(1.0, 0.23, 0.31, 0.08)
    ctx.fill_preserve()
    ctx.set_source_rgb(*hex_to_rgb("#ff3b4e"))
    ctx.set_line_width(1)
    ctx.stroke()

    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(10.5)
    ctx.set_source_rgb(*hex_to_rgb("#ff3b4e"))
    ctx.move_to(64, card_y3 + 96)
    ctx.show_text("💡 DECISION EXPLANATION & OPERATIONAL RATIONALE")

    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
    ctx.set_font_size(11)
    ctx.set_source_rgb(*hex_to_rgb("#e2e8f0"))
    ctx.move_to(64, card_y3 + 116)
    ctx.show_text("Bullish predictive advantage identified (62.0% model probability). Trading is blocked or postponed; Daily maximum loss ceiling reached (₹2,000 threshold). No virtual order generated. System is restricted to observation.")

    # 4-Pillar Decision Grid
    cells_infy = [
        ("MODEL PREDICTION", "↑ LONG (Bullish Advantage)", "#10b981"),
        ("MODEL CONFIDENCE", "65.0% Confidence", "#ffd60a"),
        ("STRATEGY STATUS", "BUY SETUP (Long Entry)", "#10b981"),
        ("RISK APPROVAL", "✕ BLOCKED (Risk Check Failed)", "#ff3b4e"),
    ]
    for ci, (clabel, cval, ccol) in enumerate(cells_infy):
        cx = 50 + ci * (cell_w + 16)
        cy = card_y3 + 140
        draw_rounded_rect(ctx, cx, cy, cell_w, 48, 6)
        ctx.set_source_rgb(*hex_to_rgb("#0b0c13"))
        ctx.fill_preserve()
        ctx.set_source_rgb(*hex_to_rgb("#1c1e2b"))
        ctx.stroke()

        ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        ctx.set_font_size(9)
        ctx.set_source_rgb(*hex_to_rgb("#9ca3af"))
        ctx.move_to(cx + 10, cy + 18)
        ctx.show_text(clabel)

        ctx.set_font_size(11)
        ctx.set_source_rgb(*hex_to_rgb(ccol))
        ctx.move_to(cx + 10, cy + 36)
        ctx.show_text(cval)

    # Probability Bar
    pbar_y2 = card_y3 + 198
    draw_rounded_rect(ctx, 50, pbar_y2, 1070, 48, 6)
    ctx.set_source_rgb(*hex_to_rgb("#090a10"))
    ctx.fill_preserve()
    ctx.set_source_rgb(*hex_to_rgb("#1a1c27"))
    ctx.stroke()

    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(9.5)
    ctx.set_source_rgb(*hex_to_rgb("#9ca3af"))
    ctx.move_to(64, pbar_y2 + 16)
    ctx.show_text("PREDICTION PROBABILITIES WITH ACTUAL CLASS LABELS")
    ctx.set_source_rgb(*hex_to_rgb("#ffd60a"))
    ctx.move_to(980, pbar_y2 + 16)
    ctx.show_text("Signal Strength: +0.420")

    draw_rounded_rect(ctx, 64, pbar_y2 + 22, 1042, 8, 4)
    ctx.set_source_rgb(*hex_to_rgb("#181926"))
    ctx.fill()

    w_long_infy = 1042 * 0.62
    w_short_infy = 1042 * 0.18
    w_noedge_infy = 1042 * 0.20

    draw_rounded_rect(ctx, 64, pbar_y2 + 22, w_long_infy, 8, 4)
    ctx.set_source_rgb(*hex_to_rgb("#10b981"))
    ctx.fill()

    draw_rounded_rect(ctx, 64 + w_long_infy, pbar_y2 + 22, w_short_infy, 8, 0)
    ctx.set_source_rgb(*hex_to_rgb("#ff3b4e"))
    ctx.fill()

    draw_rounded_rect(ctx, 64 + w_long_infy + w_short_infy, pbar_y2 + 22, w_noedge_infy, 8, 4)
    ctx.set_source_rgb(*hex_to_rgb("#64748b"))
    ctx.fill()

    ctx.select_font_face("Monospace", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(9.5)
    ctx.set_source_rgb(*hex_to_rgb("#10b981"))
    ctx.move_to(64, pbar_y2 + 40)
    ctx.show_text("● Long Success (Bullish): 62.0%   ")
    ctx.set_source_rgb(*hex_to_rgb("#ff3b4e"))
    ctx.show_text("● Short Success (Bearish): 18.0%   ")
    ctx.set_source_rgb(*hex_to_rgb("#94a3b8"))
    ctx.show_text("● No Edge (Neutral): 20.0%")

    # Trading Plan Visualization Box (Unavailable due to risk rejection)
    plan_y2 = card_y3 + 254
    draw_rounded_rect(ctx, 50, plan_y2, 1070, 75, 6)
    ctx.set_source_rgb(*hex_to_rgb("#0d0e17"))
    ctx.fill_preserve()
    ctx.set_source_rgb(*hex_to_rgb("#202334"))
    ctx.stroke()

    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(10)
    ctx.set_source_rgb(*hex_to_rgb("#ffd60a"))
    ctx.move_to(64, plan_y2 + 18)
    ctx.show_text("🎯 TRADING PLAN VISUALIZATION — ")
    ctx.set_source_rgb(*hex_to_rgb("#9ca3af"))
    ctx.select_font_face("Sans", cairo.FONT_SLANT_ITALIC, cairo.FONT_WEIGHT_NORMAL)
    ctx.show_text("Trading plan is unavailable because no actionable strategy is currently approved for this symbol.")

    plan_items_infy = [
        ("ENTRY REFERENCE", "Not Available", "#9ca3af"),
        ("STOP-LOSS", "Not Available", "#9ca3af"),
        ("TARGET PRICE", "Not Available", "#9ca3af"),
        ("RISK / REWARD", "Not Available", "#9ca3af"),
        ("POSITION SIZING", "Not Available", "#9ca3af"),
    ]
    for pi, (plabel, pval, pcol) in enumerate(plan_items_infy):
        px = 64 + pi * (pitem_w + 12)
        py = plan_y2 + 26
        draw_rounded_rect(ctx, px, py, pitem_w, 40, 4)
        ctx.set_source_rgb(*hex_to_rgb("#08090f"))
        ctx.fill_preserve()
        ctx.set_source_rgb(*hex_to_rgb("#1b1c28"))
        ctx.stroke()

        ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        ctx.set_font_size(8.5)
        ctx.set_source_rgb(*hex_to_rgb("#9ca3af"))
        ctx.move_to(px + 8, py + 14)
        ctx.show_text(plabel)

        ctx.set_font_size(10.5)
        ctx.set_source_rgb(*hex_to_rgb(pcol))
        ctx.move_to(px + 8, py + 30)
        ctx.show_text(pval)

    surface.write_to_png(str(output_path))
    print(f"Rendered: {output_path}")


def render_decision_details_zoom(output_path: Path) -> None:
    width = 1100
    height = 620
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, width, height)
    ctx = cairo.Context(surface)

    # Background
    ctx.set_source_rgb(*hex_to_rgb("#06070a"))
    ctx.paint()

    # Outer card
    draw_rounded_rect(ctx, 20, 20, 1060, 580, 12)
    ctx.set_source_rgb(*hex_to_rgb("#10111a"))
    ctx.fill_preserve()
    ctx.set_source_rgb(*hex_to_rgb("#232536"))
    ctx.stroke()

    # Title
    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(16)
    ctx.set_source_rgb(*hex_to_rgb("#ffd60a"))
    ctx.move_to(40, 52)
    ctx.show_text("🔍 Decision Details & Technical Audit Trace (Expanded View)")

    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
    ctx.set_font_size(11)
    ctx.set_source_rgb(*hex_to_rgb("#9ca3af"))
    ctx.move_to(40, 72)
    ctx.show_text("Authoritative upstream model inference, risk governance parameters, and observation provenance")

    # 3 Columns
    col_w = 320
    col_gap = 20
    col_y = 90
    col_h = 320

    columns = [
        (
            "🧠 PREDICTION & STRATEGY RATIONALE",
            [
                ("Predicted Class", "LONG_SUCCESS (Bullish)", "#ffffff"),
                ("Signal Strength", "+0.480 (Advantage)", "#ffd60a"),
                ("Strategy Direction", "LONG (Buy Setup)", "#10b981"),
                ("Market Regime", "TREND_UP (Confirmed)", "#ffffff"),
                ("Strategy Rationale", "Momentum continuation break above resistance on elevated 5m volume.", "#e2e8f0"),
            ]
        ),
        (
            "🛡️ RISK VERIFICATION & ORDER STATE",
            [
                ("Risk Gate Status", "APPROVED (Passed Limits)", "#10b981"),
                ("Risk Rationale", "All risk criteria satisfied; 0 hard stops triggered.", "#10b981"),
                ("Virtual Order Status", "FILLED (In-Memory Simulation)", "#10b981"),
                ("Virtual Trade ID", "TR-001 (Audit Ledger)", "#ffd60a"),
                ("Live Broker Safety", "LOCKED (0 live orders)", "#ff3b4e"),
            ]
        ),
        (
            "📦 PROVENANCE & TELEMETRY TRACE",
            [
                ("Data Source", "Upstox Live WebSocket Feed", "#ffffff"),
                ("Decision Timestamp", "2026-10-31 10:05:00 IST", "#ffffff"),
                ("Valid Until", "2026-10-31 10:10:00 IST", "#ffffff"),
                ("Model Version", "phase9-logistic-v1 (cal: cal-v1)", "#ffffff"),
                ("Audit Fingerprint", "4c57abf4d9c4f22e... (SHA-256)", "#ffd60a"),
            ]
        ),
    ]

    for ci, (col_title, items) in enumerate(columns):
        cx = 40 + ci * (col_w + col_gap)
        draw_rounded_rect(ctx, cx, col_y, col_w, col_h, 8)
        ctx.set_source_rgb(*hex_to_rgb("#0b0c14"))
        ctx.fill_preserve()
        ctx.set_source_rgb(*hex_to_rgb("#1d1f2d"))
        ctx.stroke()

        ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        ctx.set_font_size(10.5)
        ctx.set_source_rgb(*hex_to_rgb("#ffd60a"))
        ctx.move_to(cx + 14, col_y + 24)
        ctx.show_text(col_title)

        iy = col_y + 44
        for label, val, col in items:
            ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
            ctx.set_font_size(9)
            ctx.set_source_rgb(*hex_to_rgb("#9ca3af"))
            ctx.move_to(cx + 14, iy)
            ctx.show_text(label)

            ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
            ctx.set_font_size(10.5)
            ctx.set_source_rgb(*hex_to_rgb(col))
            ctx.move_to(cx + 14, iy + 16)
            ctx.show_text(val)

            iy += 46

    # Bottom Technical Indicators Table
    ind_y = 430
    draw_rounded_rect(ctx, 40, ind_y, 1020, 150, 8)
    ctx.set_source_rgb(*hex_to_rgb("#0b0c14"))
    ctx.fill_preserve()
    ctx.set_source_rgb(*hex_to_rgb("#1d1f2d"))
    ctx.stroke()

    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(10.5)
    ctx.set_source_rgb(*hex_to_rgb("#ffd60a"))
    ctx.move_to(54, ind_y + 24)
    ctx.show_text("📊 RELEVANT TECHNICAL INDICATORS & AUDIT VALUES")

    indicators = [
        ("RSI (14)", "64.20", "Bullish Momentum Zone (>50, <70)"),
        ("ATR (14)", "14.50", "Intraday Range Baseline"),
        ("EMA (9 / 21)", "2492.0 / 2480.0", "Golden Cross Bullish Alignment"),
        ("VWAP", "2488.50", "Price Trading Above VWAP Baseline"),
        ("VOL MULTIPLIER", "1.65x", "Elevated Volume Confirmation"),
    ]

    ind_box_w = 188
    for ii, (iname, ival, idesc) in enumerate(indicators):
        ix = 54 + ii * (ind_box_w + 12)
        iy = ind_y + 40
        draw_rounded_rect(ctx, ix, iy, ind_box_w, 88, 6)
        ctx.set_source_rgb(*hex_to_rgb("#10111a"))
        ctx.fill_preserve()
        ctx.set_source_rgb(*hex_to_rgb("#1f2130"))
        ctx.stroke()

        ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        ctx.set_font_size(9)
        ctx.set_source_rgb(*hex_to_rgb("#9ca3af"))
        ctx.move_to(ix + 10, iy + 20)
        ctx.show_text(iname)

        ctx.set_font_size(14)
        ctx.set_source_rgb(*hex_to_rgb("#ffffff"))
        ctx.move_to(ix + 10, iy + 44)
        ctx.show_text(ival)

        ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
        ctx.set_font_size(8)
        ctx.set_source_rgb(*hex_to_rgb("#ffd60a"))
        ctx.move_to(ix + 10, iy + 68)
        ctx.show_text(idesc[:26])

    surface.write_to_png(str(output_path))
    print(f"Rendered: {output_path}")


def main() -> None:
    shots_dir = Path("docs/screenshots")
    shots_dir.mkdir(parents=True, exist_ok=True)
    render_dashboard_overview(shots_dir / "stock_scanner_dashboard.png")
    render_decision_details_zoom(shots_dir / "stock_decision_card_detail.png")


if __name__ == "__main__":
    main()
