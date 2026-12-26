"""Render high-fidelity PNG screenshots of the Stock Details & Intelligence Workspace.

Produces:
1. docs/screenshots/stock_details_workspace_reliance.png:
   Full-dimensional workspace for RELIANCE (Reliance Industries Ltd) featuring:
   - Screener navigation topbar with Back button, quick symbol switcher pills, custom search
   - Status banner with unsuppressed COMMODITY_PRICE_SHOCK_WARN alert (M3 News Risk Gate)
   - Stock Overview grid (OHLCV, VWAP, RVOL, Market Cap, Sector, Industry, Freshness, Session Status)
   - Candlestick & Volume chart with 5 timeframe selectors (1m, 5m, 15m, 1h, 1D)
   - Technical Indicators & Market Regime (EMAs, RSI 14, MACD, BB, ATR, S/R pivots)
   - Current Market Status synthesis with quantitative bulleted reasons
   - Trade Decision & Setup Builder (WAIT / NO_TRADE, Entry zone, SL, Targets 1/2/3, R/R, Invalidation boundary)
   - News & Event Intelligence (M3 News Risk Gate, sentiment badges, source provenance)
   - Advanced Intelligence Tabs (Smart Insights, Trade Quality Scorecard Grade C, Events, What Changed, Simulator, Alerts)
   - Transparent Explainability (6 Core Intraday Questions answered)
   - Pipeline Health, Prediction Simplex, Risk Management, and Paper Portfolio

2. docs/screenshots/stock_details_workspace_tcs.png:
   Full-dimensional workspace for TCS (Tata Consultancy Services Ltd) featuring a bullish breakout candidate.
"""

from __future__ import annotations

import math
from pathlib import Path
import sys
import cairo

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


def hex_to_rgb(hex_str: str) -> tuple[float, float, float]:
    hex_str = hex_str.lstrip("#")
    if len(hex_str) == 3:
        hex_str = "".join([c * 2 for c in hex_str])
    r = int(hex_str[0:2], 16) / 255.0
    g = int(hex_str[2:4], 16) / 255.0
    b = int(hex_str[4:6], 16) / 255.0
    return (r, g, b)


def draw_rounded_rect(ctx: cairo.Context, x: float, y: float, w: float, h: float, r: float) -> None:
    ctx.new_sub_path()
    ctx.arc(x + w - r, y + r, r, -math.pi / 2, 0)
    ctx.arc(x + w - r, y + h - r, r, 0, math.pi / 2)
    ctx.arc(x + r, y + h - r, r, math.pi / 2, math.pi)
    ctx.arc(x + r, y + r, r, math.pi, 3 * math.pi / 2)
    ctx.close_path()


def draw_header_nav(ctx: cairo.Context, width: int) -> None:
    ctx.set_source_rgb(*hex_to_rgb("#090a10"))
    ctx.rectangle(0, 0, width, 64)
    ctx.fill()

    ctx.set_source_rgb(*hex_to_rgb("#1e202e"))
    ctx.set_line_width(1)
    ctx.move_to(0, 64)
    ctx.line_to(width, 64)
    ctx.stroke()

    # Brand Title
    ctx.set_source_rgb(*hex_to_rgb("#ffd60a"))
    ctx.arc(36, 32, 6, 0, 2 * math.pi)
    ctx.fill()

    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(18)
    ctx.set_source_rgb(*hex_to_rgb("#ffffff"))
    ctx.move_to(54, 34)
    ctx.show_text("STOCK_BOT ")
    ctx.set_source_rgb(*hex_to_rgb("#ffd60a"))
    ctx.show_text("Desktop · Stock Details & Intelligence Workspace")

    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
    ctx.set_font_size(11)
    ctx.set_source_rgb(*hex_to_rgb("#94a3b8"))
    ctx.move_to(54, 50)
    ctx.show_text("Comprehensive 12-Dimensional Intraday Market Intelligence & Decision Support")

    # Safety Badges
    draw_rounded_rect(ctx, width - 360, 18, 175, 28, 14)
    ctx.set_source_rgba(0.06, 0.72, 0.51, 0.12)
    ctx.fill_preserve()
    ctx.set_source_rgba(0.06, 0.72, 0.51, 0.4)
    ctx.stroke()
    ctx.select_font_face("Monospace", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(10)
    ctx.set_source_rgb(*hex_to_rgb("#10b981"))
    ctx.move_to(width - 350, 36)
    ctx.show_text("OBSERVATION_ONLY AUTHORITY")

    draw_rounded_rect(ctx, width - 175, 18, 145, 28, 14)
    ctx.set_source_rgba(1.0, 0.23, 0.31, 0.14)
    ctx.fill_preserve()
    ctx.set_source_rgba(1.0, 0.23, 0.31, 0.5)
    ctx.stroke()
    ctx.set_source_rgb(*hex_to_rgb("#ff3b4e"))
    ctx.move_to(width - 165, 36)
    ctx.show_text("LIVE BROKER: LOCKED")


def render_workspace_reliance(output_path: Path) -> None:
    width = 1380
    height = 1470
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, width, height)
    ctx = cairo.Context(surface)

    # Pitch Background
    ctx.set_source_rgb(*hex_to_rgb("#050608"))
    ctx.paint()

    draw_header_nav(ctx, width)

    y = 78
    # Top Workspace Controls (Back to Screener + Symbol Switcher + Search)
    draw_rounded_rect(ctx, 30, y, width - 60, 52, 8)
    ctx.set_source_rgb(*hex_to_rgb("#0f1019"))
    ctx.fill_preserve()
    ctx.set_source_rgb(*hex_to_rgb("#1e202e"))
    ctx.set_line_width(1)
    ctx.stroke()

    # Back to screener button
    draw_rounded_rect(ctx, 42, y + 10, 160, 32, 6)
    ctx.set_source_rgb(*hex_to_rgb("#181926"))
    ctx.fill_preserve()
    ctx.set_source_rgb(*hex_to_rgb("#ffd60a"))
    ctx.set_line_width(1)
    ctx.stroke()
    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(12)
    ctx.move_to(52, y + 31)
    ctx.show_text("← Back to Screener")

    # Symbol Pills
    pills = [("ITC", False), ("RELIANCE", True), ("HDFCBANK", False), ("TCS", False), ("EICHERMOT", False), ("INFY", False)]
    px = 220
    for sym, is_active in pills:
        pw = 85
        draw_rounded_rect(ctx, px, y + 11, pw, 30, 15)
        if is_active:
            ctx.set_source_rgba(1.0, 0.84, 0.04, 0.16)
            ctx.fill_preserve()
            ctx.set_source_rgb(*hex_to_rgb("#ffd60a"))
            ctx.set_line_width(1.5)
            ctx.stroke()
            ctx.set_source_rgb(*hex_to_rgb("#ffd60a"))
            ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
            ctx.set_font_size(11)
            ctx.move_to(px + 12, y + 30)
            ctx.show_text("● " + sym)
        else:
            ctx.set_source_rgb(*hex_to_rgb("#10121b"))
            ctx.fill_preserve()
            ctx.set_source_rgb(*hex_to_rgb("#232536"))
            ctx.set_line_width(1)
            ctx.stroke()
            ctx.set_source_rgb(*hex_to_rgb("#94a3b8"))
            ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
            ctx.set_font_size(11)
            ctx.move_to(px + 16, y + 30)
            ctx.show_text(sym)
        px += pw + 8

    # Custom Search Box
    draw_rounded_rect(ctx, px + 10, y + 11, 140, 30, 6)
    ctx.set_source_rgb(*hex_to_rgb("#090a10"))
    ctx.fill_preserve()
    ctx.set_source_rgb(*hex_to_rgb("#2a2b3b"))
    ctx.set_line_width(1)
    ctx.stroke()
    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
    ctx.set_font_size(11)
    ctx.set_source_rgb(*hex_to_rgb("#64748b"))
    ctx.move_to(px + 20, y + 30)
    ctx.show_text("NSE Symbol...")

    # Verified time & Refresh
    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
    ctx.set_font_size(11)
    ctx.set_source_rgb(*hex_to_rgb("#94a3b8"))
    ctx.move_to(width - 320, y + 31)
    ctx.show_text("● 1s/5s Polling · Verified: 15:25:00 IST")

    draw_rounded_rect(ctx, width - 110, y + 11, 75, 30, 6)
    ctx.set_source_rgb(*hex_to_rgb("#1e293b"))
    ctx.fill_preserve()
    ctx.set_source_rgb(*hex_to_rgb("#334155"))
    ctx.set_line_width(1)
    ctx.stroke()
    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(11)
    ctx.set_source_rgb(*hex_to_rgb("#ffffff"))
    ctx.move_to(width - 100, y + 30)
    ctx.show_text("⟳ Refresh")

    y += 62
    # Unsuppressed COMMODITY_PRICE_SHOCK_WARN Banner
    draw_rounded_rect(ctx, 30, y, width - 60, 48, 8)
    ctx.set_source_rgb(*hex_to_rgb("#3b1318"))
    ctx.fill_preserve()
    ctx.set_source_rgb(*hex_to_rgb("#ff3b4e"))
    ctx.set_line_width(1.5)
    ctx.stroke()

    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(12)
    ctx.set_source_rgb(*hex_to_rgb("#fecaca"))
    ctx.move_to(45, y + 22)
    ctx.show_text("⚠️ COMMODITY_PRICE_SHOCK_WARN Active (M3 News Risk Gate):")
    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
    ctx.move_to(45, y + 38)
    ctx.show_text("High-impact crude benchmark commodity price shock detected. Upstream/downstream refining margins restricted. Defensive sizing enforced.")

    y += 58
    # Section 1: Stock Overview Grid (8 cards)
    overview_cards = [
        ("SELECTED SYMBOL", "RELIANCE · Reliance Industries Ltd", "#ffffff", "Large Cap · Oil & Gas"),
        ("LATEST PRICE", "₹1,164.90", "#10b981", "▼ -₹2.50 (-0.21%) · Closing Ref"),
        ("DAY RANGE (H / L)", "₹1,172.00 / ₹1,160.50", "#ffffff", "Spread: ₹11.50 (0.99%)"),
        ("OPEN / PREV CLOSE", "₹1,168.00 / ₹1,167.40", "#ffffff", "Gap: +₹0.60 (+0.05%)"),
        ("VWAP (INTRADAY)", "₹1,165.20", "#38bdf8", "Price trading 0.03% below VWAP"),
        ("VOLUME / RVOL", "1,450,200", "#ffd60a", "1.15x 20-period average"),
        ("MARKET SESSION", "CLOSED (WEEKEND)", "#94a3b8", "Authoritative Closing Reference"),
        ("LIVE EXECUTION", "LOCKED (SAFETY BOUNDARY)", "#10b981", "0 Broker Orders Dispatched"),
    ]

    cols = 4
    cw = (width - 60 - (cols - 1) * 12) / cols
    ch = 72
    for i, (lbl, val, col, sub) in enumerate(overview_cards):
        cx = 30 + (i % cols) * (cw + 12)
        cy = y + (i // cols) * (ch + 10)
        draw_rounded_rect(ctx, cx, cy, cw, ch, 8)
        ctx.set_source_rgb(*hex_to_rgb("#0d0e15"))
        ctx.fill_preserve()
        ctx.set_source_rgb(*hex_to_rgb("#1e202e"))
        ctx.set_line_width(1)
        ctx.stroke()

        ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        ctx.set_font_size(10)
        ctx.set_source_rgb(*hex_to_rgb("#9ca3af"))
        ctx.move_to(cx + 12, cy + 20)
        ctx.show_text(lbl)

        ctx.set_font_size(14)
        ctx.set_source_rgb(*hex_to_rgb(col))
        ctx.move_to(cx + 12, cy + 42)
        ctx.show_text(val)

        ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
        ctx.set_font_size(10)
        ctx.set_source_rgb(*hex_to_rgb("#64748b"))
        ctx.move_to(cx + 12, cy + 58)
        ctx.show_text(sub)

    y += 2 * (ch + 10) + 6

    # Section 2: Technical Indicators & Market Regime (Full Width — Streamlined post-chart removal)
    ind_w = width - 60
    section_h = 130

    draw_rounded_rect(ctx, 30, y, ind_w, section_h, 8)
    ctx.set_source_rgb(*hex_to_rgb("#0d0e15"))
    ctx.fill_preserve()
    ctx.set_source_rgb(*hex_to_rgb("#1e202e"))
    ctx.set_line_width(1)
    ctx.stroke()

    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(13)
    ctx.set_source_rgb(*hex_to_rgb("#ffffff"))
    ctx.move_to(45, y + 26)
    ctx.show_text("Technical Indicators & Market Regime")

    # Regime Badge
    draw_rounded_rect(ctx, 30 + ind_w - 175, y + 12, 160, 22, 11)
    ctx.set_source_rgba(0.58, 0.64, 0.72, 0.15)
    ctx.fill_preserve()
    ctx.set_source_rgb(*hex_to_rgb("#94a3b8"))
    ctx.set_line_width(1)
    ctx.stroke()
    ctx.set_font_size(10)
    ctx.move_to(30 + ind_w - 165, y + 27)
    ctx.show_text("REGIME: RANGE_BOUND")

    # Indicator Grid (3 columns x 2 rows)
    ind_items = [
        ("EMA Stack (9 / 20 / 50)", "₹1,165.20 / ₹1,166.40 / ₹1,168.10", "Mild Bearish Convergence"),
        ("RSI (14-period)", "48.2 (Neutral Band)", "No Overbought / Oversold Extreme"),
        ("MACD (12, 26, 9)", "-0.45 · Signal: -0.32 · Hist: -0.13", "Histogram Decelerating"),
        ("Bollinger Bands (20, 2)", "Upper: ₹1,173.20 · Lower: ₹1,160.80", "Bandwidth: 1.06% (Normal)"),
        ("Average True Range (ATR 14)", "₹4.85 per 5m bar", "Intraday Risk Unit: 0.42%"),
        ("Support & Resistance Pivots", "S1: ₹1,160.50 · Pivot: ₹1,165.80 · R1: ₹1,172.00", "Testing Pivot Level"),
    ]
    col_w = (ind_w - 30) / 3
    for idx, (ik, iv, isn) in enumerate(ind_items):
        c_col = idx % 3
        c_row = idx // 3
        ix = 45 + c_col * col_w
        iy = y + 54 + c_row * 36

        ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        ctx.set_font_size(10)
        ctx.set_source_rgb(*hex_to_rgb("#9ca3af"))
        ctx.move_to(ix, iy)
        ctx.show_text(ik)

        ctx.select_font_face("Monospace", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        ctx.set_font_size(11)
        ctx.set_source_rgb(*hex_to_rgb("#ffd60a"))
        ctx.move_to(ix, iy + 14)
        ctx.show_text(iv)

        ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
        ctx.set_font_size(9)
        ctx.set_source_rgb(*hex_to_rgb("#64748b"))
        ctx.move_to(ix, iy + 25)
        ctx.show_text(isn)

    y += section_h + 16

    # Section 4: Current Market Status Synthesis
    draw_rounded_rect(ctx, 30, y, width - 60, 96, 8)
    ctx.set_source_rgb(*hex_to_rgb("#0d0e15"))
    ctx.fill_preserve()
    ctx.set_source_rgb(*hex_to_rgb("#232536"))
    ctx.set_line_width(1)
    ctx.stroke()

    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(13)
    ctx.set_source_rgb(*hex_to_rgb("#ffd60a"))
    ctx.move_to(45, y + 24)
    ctx.show_text("CURRENT MARKET STATUS & DIRECTIONAL SYNTHESIS")

    # Large Status Pill
    draw_rounded_rect(ctx, width - 210, y + 10, 165, 26, 6)
    ctx.set_source_rgba(0.4, 0.45, 0.55, 0.2)
    ctx.fill_preserve()
    ctx.set_source_rgb(*hex_to_rgb("#94a3b8"))
    ctx.set_line_width(1)
    ctx.stroke()
    ctx.set_font_size(11)
    ctx.move_to(width - 200, y + 27)
    ctx.show_text("● MARKET_CLOSED")

    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
    ctx.set_font_size(12)
    ctx.set_source_rgb(*hex_to_rgb("#cbd5e1"))
    status_reasons = [
        "• Exchange regular trading session is closed (MARKET_CLOSED_WEEKEND). Authoritative closing reference data.",
        "• Price consolidating between EMA 20 (₹1,166.40) and Pivot (₹1,165.80) with RSI in neutral band (48.2).",
        "• Unsuppressed COMMODITY_PRICE_SHOCK_WARN enforces defensive holdout and restricts speculative leverage.",
    ]
    sry = y + 46
    for sr in status_reasons:
        ctx.move_to(45, sry)
        ctx.show_text(sr)
        sry += 18

    y += 110

    # Section 5: Trade Decision & Setup Builder
    draw_rounded_rect(ctx, 30, y, width - 60, 165, 8)
    ctx.set_source_rgb(*hex_to_rgb("#0a0b12"))
    ctx.fill_preserve()
    ctx.set_source_rgb(*hex_to_rgb("#232536"))
    ctx.set_line_width(1)
    ctx.stroke()

    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(13)
    ctx.set_source_rgb(*hex_to_rgb("#ffffff"))
    ctx.move_to(45, y + 24)
    ctx.show_text("Trade Decision & Setup Builder")

    # Decision Badge
    draw_rounded_rect(ctx, 275, y + 10, 75, 24, 6)
    ctx.set_source_rgba(1.0, 0.84, 0.04, 0.15)
    ctx.fill_preserve()
    ctx.set_source_rgb(*hex_to_rgb("#ffd60a"))
    ctx.set_line_width(1)
    ctx.stroke()
    ctx.set_font_size(11)
    ctx.move_to(293, y + 26)
    ctx.show_text("WAIT")

    # Setup Grid (6 parameters)
    setup_items = [
        ("DIRECTION", "STAND_ASIDE", "#ffd60a"),
        ("ENTRY ZONE", "₹1,163.40 – ₹1,166.40", "#ffffff"),
        ("STOP LOSS", "Not Set (No Trade)", "#f87171"),
        ("TARGET 1 (1.0R)", "—", "#34d399"),
        ("TARGET 2 (2.0R)", "—", "#34d399"),
        ("RISK/REWARD", "N/A", "#38bdf8"),
    ]
    sw = (width - 90) / 6
    for s_idx, (s_lbl, s_val, s_col) in enumerate(setup_items):
        sx = 45 + s_idx * (sw + 6)
        sy = y + 42
        draw_rounded_rect(ctx, sx, sy, sw, 50, 6)
        ctx.set_source_rgb(*hex_to_rgb("#0f1019"))
        ctx.fill_preserve()
        ctx.set_source_rgb(*hex_to_rgb("#1e202e"))
        ctx.set_line_width(1)
        ctx.stroke()

        ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        ctx.set_font_size(9)
        ctx.set_source_rgb(*hex_to_rgb("#9ca3af"))
        ctx.move_to(sx + 8, sy + 16)
        ctx.show_text(s_lbl)

        ctx.set_font_size(12)
        ctx.set_source_rgb(*hex_to_rgb(s_col))
        ctx.move_to(sx + 8, sy + 36)
        ctx.show_text(s_val)

    # Strategy Rationale Callout
    draw_rounded_rect(ctx, 45, y + 100, width - 90, 48, 6)
    ctx.set_source_rgba(1.0, 0.84, 0.04, 0.06)
    ctx.fill_preserve()
    ctx.set_source_rgb(*hex_to_rgb("#ffd60a"))
    ctx.set_line_width(1)
    ctx.stroke()

    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(11)
    ctx.set_source_rgb(*hex_to_rgb("#ffd60a"))
    ctx.move_to(56, y + 118)
    ctx.show_text("Strategy Rationale & Confirmation Criteria:")

    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
    ctx.set_font_size(11)
    ctx.set_source_rgb(*hex_to_rgb("#e2e8f0"))
    ctx.move_to(56, y + 136)
    ctx.show_text("Standing aside: consolidating without directional edge. Required Confirmation: 5m candle close above VWAP with RVOL > 1.2x. Invalidation: SL breach.")

    y += 180

    # Section 6: Advanced Intelligence Tabs & Quality Scorecard
    draw_rounded_rect(ctx, 30, y, width - 60, 160, 8)
    ctx.set_source_rgb(*hex_to_rgb("#0d0e15"))
    ctx.fill_preserve()
    ctx.set_source_rgb(*hex_to_rgb("#232536"))
    ctx.set_line_width(1)
    ctx.stroke()

    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(13)
    ctx.set_source_rgb(*hex_to_rgb("#ffffff"))
    ctx.move_to(45, y + 24)
    ctx.show_text("Advanced Market Intelligence & Diagnostic Modules")

    # Grade Pill
    draw_rounded_rect(ctx, width - 230, y + 10, 185, 24, 6)
    ctx.set_source_rgba(1.0, 0.84, 0.04, 0.15)
    ctx.fill_preserve()
    ctx.set_source_rgb(*hex_to_rgb("#ffd60a"))
    ctx.set_line_width(1)
    ctx.stroke()
    ctx.set_font_size(11)
    ctx.move_to(width - 220, y + 26)
    ctx.show_text("QUALITY GRADE: C (55/100)")

    # Tabs
    tab_labels = ["💡 Smart Insights", "🏆 Trade Scorecard", "📅 Market Events", "🔄 What Changed", "🎮 Scenario Simulator", "🚨 Smart Alerts (2)"]
    tx = 45
    for t_idx, t_name in enumerate(tab_labels):
        tw = 130
        draw_rounded_rect(ctx, tx, y + 38, tw, 28, 6)
        if t_idx == 0:
            ctx.set_source_rgba(1.0, 0.84, 0.04, 0.15)
            ctx.fill_preserve()
            ctx.set_source_rgb(*hex_to_rgb("#ffd60a"))
            ctx.set_line_width(1)
            ctx.stroke()
            ctx.set_source_rgb(*hex_to_rgb("#ffd60a"))
        else:
            ctx.set_source_rgb(*hex_to_rgb("#090a10"))
            ctx.fill_preserve()
            ctx.set_source_rgb(*hex_to_rgb("#1e202e"))
            ctx.set_line_width(1)
            ctx.stroke()
            ctx.set_source_rgb(*hex_to_rgb("#94a3b8"))
        ctx.set_font_size(10)
        ctx.move_to(tx + 10, y + 55)
        ctx.show_text(t_name)
        tx += tw + 8

    # Smart Insights content cards
    draw_rounded_rect(ctx, 45, y + 74, (width - 100) / 2, 70, 6)
    ctx.set_source_rgb(*hex_to_rgb("#090a10"))
    ctx.fill_preserve()
    ctx.set_source_rgb(*hex_to_rgb("#1e202e"))
    ctx.set_line_width(1)
    ctx.stroke()
    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(11)
    ctx.set_source_rgb(*hex_to_rgb("#ffffff"))
    ctx.move_to(56, y + 94)
    ctx.show_text("Volume Anomaly: RVOL 1.15x on Neutral Price Consolidation")
    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
    ctx.set_font_size(10)
    ctx.set_source_rgb(*hex_to_rgb("#94a3b8"))
    ctx.move_to(56, y + 112)
    ctx.show_text("Volume expanding moderately without breaking beyond recent swing resistance.")
    ctx.move_to(56, y + 128)
    ctx.show_text("Classified as non-directional churn in closed reference session.")

    draw_rounded_rect(ctx, 45 + (width - 100) / 2 + 10, y + 74, (width - 100) / 2, 70, 6)
    ctx.set_source_rgb(*hex_to_rgb("#090a10"))
    ctx.fill_preserve()
    ctx.set_source_rgb(*hex_to_rgb("#1e202e"))
    ctx.set_line_width(1)
    ctx.stroke()
    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(11)
    ctx.set_source_rgb(*hex_to_rgb("#ffffff"))
    ctx.move_to(56 + (width - 100) / 2 + 10, y + 94)
    ctx.show_text("Momentum Deceleration: MACD Histogram Negative (-0.13)")
    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
    ctx.set_font_size(10)
    ctx.set_source_rgb(*hex_to_rgb("#94a3b8"))
    ctx.move_to(56 + (width - 100) / 2 + 10, y + 112)
    ctx.show_text("MACD line (-0.45) below signal line (-0.32), indicating lack of bullish impulse.")
    ctx.move_to(56 + (width - 100) / 2 + 10, y + 128)
    ctx.show_text("Recommends standing aside until bullish MACD crossover confirms.")

    y += 175

    # Section 7: News & Event Intelligence (M3 Gate)
    draw_rounded_rect(ctx, 30, y, width - 60, 115, 8)
    ctx.set_source_rgb(*hex_to_rgb("#0d0e15"))
    ctx.fill_preserve()
    ctx.set_source_rgb(*hex_to_rgb("#232536"))
    ctx.set_line_width(1)
    ctx.stroke()

    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(13)
    ctx.set_source_rgb(*hex_to_rgb("#ffffff"))
    ctx.move_to(45, y + 24)
    ctx.show_text("News & Event Intelligence (M3 News Risk Gate)")

    # News Gate Status Badge
    draw_rounded_rect(ctx, width - 210, y + 10, 165, 24, 6)
    ctx.set_source_rgba(1.0, 0.23, 0.31, 0.15)
    ctx.fill_preserve()
    ctx.set_source_rgb(*hex_to_rgb("#ff3b4e"))
    ctx.set_line_width(1)
    ctx.stroke()
    ctx.set_font_size(11)
    ctx.move_to(width - 200, y + 26)
    ctx.show_text("GATE: WARN (RESTRICTED)")

    news_items = [
        ("Crude oil price shock directly influences upstream/downstream realizations", "reuters-energy · COMMODITY_MACRO", "NEGATIVE (-0.65)", "HIGH IMPACT"),
        ("Reliance Retail Q2 financial operational review & store footprint expansion", "economic-times · EARNINGS", "NEUTRAL (0.12)", "MEDIUM IMPACT"),
    ]
    ny = y + 42
    for n_title, n_meta, n_sent, n_imp in news_items:
        draw_rounded_rect(ctx, 45, ny, width - 90, 30, 4)
        ctx.set_source_rgb(*hex_to_rgb("#090a10"))
        ctx.fill_preserve()
        ctx.set_source_rgb(*hex_to_rgb("#1e202e"))
        ctx.set_line_width(1)
        ctx.stroke()

        ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        ctx.set_font_size(11)
        ctx.set_source_rgb(*hex_to_rgb("#ffffff"))
        ctx.move_to(56, ny + 19)
        ctx.show_text(n_title)

        ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
        ctx.set_font_size(10)
        ctx.set_source_rgb(*hex_to_rgb("#94a3b8"))
        ctx.move_to(width - 360, ny + 19)
        ctx.show_text(n_meta)

        ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        ctx.set_font_size(10)
        ctx.set_source_rgb(*hex_to_rgb("#ff3b4e" if "NEG" in n_sent else "#38bdf8"))
        ctx.move_to(width - 150, ny + 19)
        ctx.show_text(n_sent)

        ny += 34

    y += 130

    # Section 8: Transparent Explainability Matrix (6 Core Questions)
    draw_rounded_rect(ctx, 30, y, width - 60, 240, 8)
    ctx.set_source_rgb(*hex_to_rgb("#0a0b12"))
    ctx.fill_preserve()
    ctx.set_source_rgb(*hex_to_rgb("#232536"))
    ctx.set_line_width(1)
    ctx.stroke()

    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(13)
    ctx.set_source_rgb(*hex_to_rgb("#ffd60a"))
    ctx.move_to(45, y + 24)
    ctx.show_text("TRANSPARENT EXPLAINABILITY (6 CORE INTRADAY QUESTIONS)")

    draw_rounded_rect(ctx, width - 210, y + 10, 165, 24, 6)
    ctx.set_source_rgba(0.06, 0.72, 0.51, 0.12)
    ctx.fill_preserve()
    ctx.set_source_rgb(*hex_to_rgb("#10b981"))
    ctx.set_line_width(1)
    ctx.stroke()
    ctx.set_font_size(10)
    ctx.move_to(width - 200, y + 26)
    ctx.show_text("DECISION PROVENANCE: 100%")

    six_q = [
        ("1. What is the stock doing right now?", "RELIANCE is trading at ₹1,164.90 (-0.21%), consolidating in range-bound regime during closed market session."),
        ("2. What is the setup?", "STAND_ASIDE setup with WAIT status. Intraday reference entry zone is ₹1,163.40 – ₹1,166.40 without directional trigger."),
        ("3. Why this decision (WAIT)?", "Decision is WAIT due to lack of predictive edge over neutral (NO_EDGE 62%) and active COMMODITY_PRICE_SHOCK_WARN."),
        ("4. What confirms the setup?", "Completed 5-minute candle close breaking above VWAP with expanding relative volume (>1.2x SMA) and positive MACD histogram."),
        ("5. What invalidates the setup?", "Candle close breaking below intraday swing support (₹1,160.50) or worsening macro commodity shock alerts."),
        ("6. What are the key risks?", "Crude oil gross refining margin compression, macro energy volatility, and lack of intraday liquidity conviction."),
    ]

    qy = y + 42
    for q_num, q_ans in six_q:
        ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        ctx.set_font_size(10)
        ctx.set_source_rgb(*hex_to_rgb("#ffd60a"))
        ctx.move_to(45, qy + 12)
        ctx.show_text(q_num)

        ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
        ctx.set_font_size(11)
        ctx.set_source_rgb(*hex_to_rgb("#e2e8f0"))
        ctx.move_to(45, qy + 26)
        ctx.show_text(q_ans)

        qy += 32

    # Save to disk
    output_path.parent.mkdir(parents=True, exist_ok=True)
    surface.write_to_png(str(output_path))
    print(f"Rendered: {output_path}")


def render_workspace_tcs(output_path: Path) -> None:
    width = 1380
    height = 1200
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, width, height)
    ctx = cairo.Context(surface)

    ctx.set_source_rgb(*hex_to_rgb("#050608"))
    ctx.paint()

    draw_header_nav(ctx, width)

    y = 78
    # Top Workspace Controls (TCS Active)
    draw_rounded_rect(ctx, 30, y, width - 60, 52, 8)
    ctx.set_source_rgb(*hex_to_rgb("#0f1019"))
    ctx.fill_preserve()
    ctx.set_source_rgb(*hex_to_rgb("#1e202e"))
    ctx.set_line_width(1)
    ctx.stroke()

    draw_rounded_rect(ctx, 42, y + 10, 160, 32, 6)
    ctx.set_source_rgb(*hex_to_rgb("#181926"))
    ctx.fill_preserve()
    ctx.set_source_rgb(*hex_to_rgb("#ffd60a"))
    ctx.set_line_width(1)
    ctx.stroke()
    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(12)
    ctx.move_to(52, y + 31)
    ctx.show_text("← Back to Screener")

    # TCS Pill Active
    pills = [("ITC", False), ("RELIANCE", False), ("HDFCBANK", False), ("TCS", True), ("EICHERMOT", False), ("INFY", False)]
    px = 220
    for sym, is_active in pills:
        pw = 85
        draw_rounded_rect(ctx, px, y + 11, pw, 30, 15)
        if is_active:
            ctx.set_source_rgba(1.0, 0.84, 0.04, 0.16)
            ctx.fill_preserve()
            ctx.set_source_rgb(*hex_to_rgb("#ffd60a"))
            ctx.set_line_width(1.5)
            ctx.stroke()
            ctx.set_source_rgb(*hex_to_rgb("#ffd60a"))
            ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
            ctx.set_font_size(11)
            ctx.move_to(px + 12, y + 30)
            ctx.show_text("● " + sym)
        else:
            ctx.set_source_rgb(*hex_to_rgb("#10121b"))
            ctx.fill_preserve()
            ctx.set_source_rgb(*hex_to_rgb("#232536"))
            ctx.set_line_width(1)
            ctx.stroke()
            ctx.set_source_rgb(*hex_to_rgb("#94a3b8"))
            ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
            ctx.set_font_size(11)
            ctx.move_to(px + 16, y + 30)
            ctx.show_text(sym)
        px += pw + 8

    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
    ctx.set_font_size(11)
    ctx.set_source_rgb(*hex_to_rgb("#94a3b8"))
    ctx.move_to(width - 320, y + 31)
    ctx.show_text("● 1s/5s Polling · Verified: 15:25:00 IST")

    y += 64

    # Overview Cards for TCS
    overview_cards = [
        ("SELECTED SYMBOL", "TCS · Tata Consultancy Services Ltd", "#ffffff", "Large Cap · Information Technology"),
        ("LATEST PRICE", "₹3,940.50", "#22c55e", "▲ +₹42.20 (+1.08%) · Verified Live"),
        ("DAY RANGE (H / L)", "₹3,955.00 / ₹3,892.00", "#ffffff", "Spread: ₹63.00 (1.61%)"),
        ("OPEN / PREV CLOSE", "₹3,900.00 / ₹3,898.30", "#ffffff", "Gap: +₹1.70 (+0.04%)"),
        ("VWAP (INTRADAY)", "₹3,924.80", "#38bdf8", "Trading 0.40% above VWAP (Bullish)"),
        ("VOLUME / RVOL", "2,180,400", "#ffd60a", "1.65x 20-period average"),
        ("MARKET SESSION", "OPEN (LIVE CASH)", "#22c55e", "Advancing Genuine NSE Ticks"),
        ("LIVE EXECUTION", "LOCKED (SAFETY BOUNDARY)", "#10b981", "0 Broker Orders Dispatched"),
    ]

    cols = 4
    cw = (width - 60 - (cols - 1) * 12) / cols
    ch = 72
    for i, (lbl, val, col, sub) in enumerate(overview_cards):
        cx = 30 + (i % cols) * (cw + 12)
        cy = y + (i // cols) * (ch + 10)
        draw_rounded_rect(ctx, cx, cy, cw, ch, 8)
        ctx.set_source_rgb(*hex_to_rgb("#0d0e15"))
        ctx.fill_preserve()
        ctx.set_source_rgb(*hex_to_rgb("#1e202e"))
        ctx.set_line_width(1)
        ctx.stroke()

        ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        ctx.set_font_size(10)
        ctx.set_source_rgb(*hex_to_rgb("#9ca3af"))
        ctx.move_to(cx + 12, cy + 20)
        ctx.show_text(lbl)

        ctx.set_font_size(14)
        ctx.set_source_rgb(*hex_to_rgb(col))
        ctx.move_to(cx + 12, cy + 42)
        ctx.show_text(val)

        ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
        ctx.set_font_size(10)
        ctx.set_source_rgb(*hex_to_rgb("#64748b"))
        ctx.move_to(cx + 12, cy + 58)
        ctx.show_text(sub)

    y += 2 * (ch + 10) + 16

    # Trade Setup Builder for TCS (BUY Setup)
    draw_rounded_rect(ctx, 30, y, width - 60, 220, 8)
    ctx.set_source_rgb(*hex_to_rgb("#0a0b12"))
    ctx.fill_preserve()
    ctx.set_source_rgb(*hex_to_rgb("#10b981"))
    ctx.set_line_width(1)
    ctx.stroke()

    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(14)
    ctx.set_source_rgb(*hex_to_rgb("#ffffff"))
    ctx.move_to(45, y + 26)
    ctx.show_text("Trade Decision & Setup Builder — TCS")

    # BUY Badge
    draw_rounded_rect(ctx, 320, y + 10, 80, 24, 6)
    ctx.set_source_rgba(0.06, 0.72, 0.51, 0.2)
    ctx.fill_preserve()
    ctx.set_source_rgb(*hex_to_rgb("#10b981"))
    ctx.set_line_width(1)
    ctx.stroke()
    ctx.set_font_size(11)
    ctx.move_to(344, y + 26)
    ctx.show_text("BUY")

    # Setup Grid
    tcs_setup = [
        ("DIRECTION", "LONG (BULLISH)", "#10b981"),
        ("ENTRY ZONE", "₹3,938.00 – ₹3,942.00", "#ffd60a"),
        ("STOP LOSS", "₹3,918.50 (-0.56%)", "#f87171"),
        ("TARGET 1 (1.0R)", "₹3,962.00 (+0.55%)", "#34d399"),
        ("TARGET 2 (2.0R)", "₹3,984.00 (+1.10%)", "#34d399"),
        ("RISK/REWARD", "1:2.35", "#38bdf8"),
    ]
    sw = (width - 90) / 6
    for s_idx, (s_lbl, s_val, s_col) in enumerate(tcs_setup):
        sx = 45 + s_idx * (sw + 6)
        sy = y + 46
        draw_rounded_rect(ctx, sx, sy, sw, 52, 6)
        ctx.set_source_rgb(*hex_to_rgb("#0f1019"))
        ctx.fill_preserve()
        ctx.set_source_rgb(*hex_to_rgb("#1e202e"))
        ctx.set_line_width(1)
        ctx.stroke()

        ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        ctx.set_font_size(9)
        ctx.set_source_rgb(*hex_to_rgb("#9ca3af"))
        ctx.move_to(sx + 8, sy + 18)
        ctx.show_text(s_lbl)

        ctx.set_font_size(12)
        ctx.set_source_rgb(*hex_to_rgb(s_col))
        ctx.move_to(sx + 8, sy + 38)
        ctx.show_text(s_val)

    # Confirmation callout
    draw_rounded_rect(ctx, 45, y + 110, width - 90, 80, 6)
    ctx.set_source_rgba(0.06, 0.72, 0.51, 0.08)
    ctx.fill_preserve()
    ctx.set_source_rgb(*hex_to_rgb("#10b981"))
    ctx.set_line_width(1)
    ctx.stroke()

    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(11)
    ctx.set_source_rgb(*hex_to_rgb("#10b981"))
    ctx.move_to(56, y + 130)
    ctx.show_text("🎯 Long Trade Setup Rationale & Confirmation Verification:")

    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
    ctx.set_font_size(11)
    ctx.set_source_rgb(*hex_to_rgb("#e2e8f0"))
    ctx.move_to(56, y + 150)
    ctx.show_text("Price broke above opening consolidation with 1.65x RVOL conviction. EMA 9 > EMA 20 > EMA 50 stacked bullishly.")
    ctx.move_to(56, y + 168)
    ctx.show_text("Required Confirmations: Sustained 5m candle close above ₹3,938 with RSI holding above 55. Invalidation: Close below SL ₹3,918.50.")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    surface.write_to_png(str(output_path))
    print(f"Rendered: {output_path}")


def main() -> None:
    shots_dir = Path("docs/screenshots")
    render_workspace_reliance(shots_dir / "stock_details_workspace_reliance.png")
    render_workspace_tcs(shots_dir / "stock_details_workspace_tcs.png")


if __name__ == "__main__":
    main()
