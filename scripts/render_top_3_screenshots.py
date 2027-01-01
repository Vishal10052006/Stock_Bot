"""Render high-fidelity PNG screenshots of the Top 3 Intraday Stock Selection Engine.

Produces:
1. docs/screenshots/top_3_intraday_picks_dashboard.png:
   Selected Top Intraday Picks with rank badges (#1, #2, #3), composite opportunity scores,
   13 required fields, decision rationale, trading plan geometry, and universe rejection audit.
2. docs/screenshots/top_3_no_opportunity_dashboard.png:
   Prominent NO QUALIFIED INTRADAY OPPORTUNITY banner showing quality over quantity
   enforcement and full rejection audit table when zero stocks pass hard gates.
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


def draw_header_nav(ctx: cairo.Context, width: int, active_tab: str = "Top 3 Intraday Picks") -> None:
    ctx.set_source_rgb(*hex_to_rgb("#090a10"))
    ctx.rectangle(0, 0, width, 64)
    ctx.fill()
    ctx.set_source_rgb(*hex_to_rgb("#1e202f"))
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
    ctx.show_text("Desktop · Top 3 Selection Engine")

    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
    ctx.set_font_size(11)
    ctx.set_source_rgb(*hex_to_rgb("#94a3b8"))
    ctx.move_to(54, 50)
    ctx.show_text("Model-Driven Intraday Candidate Selection · Quality Over Quantity")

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


def render_top_3_picks_dashboard(output_path: Path) -> None:
    width = 1260
    height = 1120
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, width, height)
    ctx = cairo.Context(surface)

    # Background
    ctx.set_source_rgb(*hex_to_rgb("#050608"))
    ctx.paint()

    draw_header_nav(ctx, width)

    y = 80
    # Top 3 Header Banner
    draw_rounded_rect(ctx, 30, y, width - 60, 60, 10)
    ctx.set_source_rgb(*hex_to_rgb("#10121a"))
    ctx.fill_preserve()
    ctx.set_source_rgb(*hex_to_rgb("#232538"))
    ctx.set_line_width(1)
    ctx.stroke()

    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(15)
    ctx.set_source_rgb(*hex_to_rgb("#ffd60a"))
    ctx.move_to(50, y + 26)
    ctx.show_text("🎯 TOP 3 INTRADAY PICKS  ")
    ctx.set_font_size(12)
    ctx.set_source_rgb(*hex_to_rgb("#10b981"))
    ctx.show_text("READY (AUTOMATED SELECTION ACTIVE)")

    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
    ctx.set_font_size(11)
    ctx.set_source_rgb(*hex_to_rgb("#94a3b8"))
    ctx.move_to(50, y + 46)
    ctx.show_text("DECISION TIME: ")
    ctx.set_source_rgb(*hex_to_rgb("#ffffff"))
    ctx.show_text("2026-10-31 10:05:00 IST    ")
    ctx.set_source_rgb(*hex_to_rgb("#94a3b8"))
    ctx.show_text("UNIVERSE: ")
    ctx.set_source_rgb(*hex_to_rgb("#ffd60a"))
    ctx.show_text("5 Symbols Evaluated    ")
    ctx.set_source_rgb(*hex_to_rgb("#94a3b8"))
    ctx.show_text("QUALIFIED: ")
    ctx.set_source_rgb(*hex_to_rgb("#10b981"))
    ctx.show_text("2 Opportunities Qualified (Quality Over Quantity)")

    # Executive metrics grid
    y += 74
    metric_labels = [
        ("TOTAL SCANNED", "5", "Universe Stocks", "#ffffff", "#3b82f6"),
        ("VALID OPPORTUNITIES", "2", "Top Picks", "#10b981", "#10b981"),
        ("NO-EDGE SYMBOLS", "1", "Standing Aside", "#94a3b8", "#64748b"),
        ("RISK-BLOCKED", "1", "Halted by Risk Engine", "#ff3b4e", "#ff3b4e"),
        ("STALE DATA", "1", "> 300s Age Check", "#f59e0b", "#f59e0b"),
        ("VIRTUAL ORDERS", "2", "Paper Simulation", "#ffd60a", "#ffd60a"),
    ]
    card_w = (width - 60 - 50) / 6
    for i, (lbl, val, sub, col, bar_col) in enumerate(metric_labels):
        mx = 30 + i * (card_w + 10)
        draw_rounded_rect(ctx, mx, y, card_w, 64, 8)
        ctx.set_source_rgb(*hex_to_rgb("#0b0c13"))
        ctx.fill_preserve()
        ctx.set_source_rgb(*hex_to_rgb("#1c1d2a"))
        ctx.stroke()

        # Top color accent
        ctx.rectangle(mx + 6, y, card_w - 12, 2.5)
        ctx.set_source_rgb(*hex_to_rgb(bar_col))
        ctx.fill()

        ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        ctx.set_font_size(9)
        ctx.set_source_rgb(*hex_to_rgb("#94a3b8"))
        ctx.move_to(mx + 10, y + 20)
        ctx.show_text(lbl)

        ctx.set_font_size(20)
        ctx.set_source_rgb(*hex_to_rgb(col))
        ctx.move_to(mx + 10, y + 44)
        ctx.show_text(val)

        ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
        ctx.set_font_size(9)
        ctx.set_source_rgb(*hex_to_rgb("#64748b"))
        ctx.move_to(mx + 10, y + 56)
        ctx.show_text(sub)

    # Candidate 1: RELIANCE (Rank 1 - Gold)
    y += 82
    draw_candidate_card(
        ctx,
        x=30,
        y=y,
        w=width - 60,
        rank=1,
        rank_badge="🥇 #1 TOP SELECTION",
        rank_badge_bg=(1.0, 0.84, 0.04, 0.15),
        rank_badge_border="#ffd60a",
        rank_badge_fg="#ffd60a",
        symbol="RELIANCE",
        company="Reliance Industries Ltd",
        direction="LONG",
        score="0.842",
        score_meaning="Composite score 0.842 integrates 68.0% model prob, +48.0% edge, 2.50R RR, and uptrend regime.",
        price="₹2,500.00",
        freshness="LIVE FRESH (15s)",
        rationale="Qualified LONG setup: Model projects 68.0% directional probability with +48.0% edge over neutral. Target ₹2,540 offers 2.50R efficiency with validated risk clearance.",
        p_long="68.0%",
        p_short="12.0%",
        p_noedge="20.0%",
        p_long_val=0.68,
        p_short_val=0.12,
        p_noedge_val=0.20,
        conf="85.0% Confidence",
        entry="₹2,490.00",
        stop="₹2,470.00",
        target="₹2,540.00",
        rr="2.50 R",
        pos_size="40 Shares (₹1,000 Risk)",
        model_ver="phase9-logistic-v1 (cal: cal-isotonic-v1)",
    )

    # Candidate 2: TCS (Rank 2 - Cyan/Silver)
    y += 330
    draw_candidate_card(
        ctx,
        x=30,
        y=y,
        w=width - 60,
        rank=2,
        rank_badge="🥈 #2 RUNNER UP",
        rank_badge_bg=(0.22, 0.74, 0.97, 0.15),
        rank_badge_border="#38bdf8",
        rank_badge_fg="#38bdf8",
        symbol="TCS",
        company="Tata Consultancy Services Ltd",
        direction="SHORT",
        score="0.785",
        score_meaning="Composite score 0.785 integrates 65.0% bearish prob, +45.0% edge, 3.00R RR, and range regime.",
        price="₹3,800.00",
        freshness="LIVE FRESH (30s)",
        rationale="Qualified SHORT setup: Model projects 65.0% directional probability with +45.0% edge over neutral. Target ₹3,720 offers 3.00R efficiency with validated risk clearance.",
        p_long="15.0%",
        p_short="65.0%",
        p_noedge="20.0%",
        p_long_val=0.15,
        p_short_val=0.65,
        p_noedge_val=0.20,
        conf="80.0% Confidence",
        entry="₹3,810.00",
        stop="₹3,840.00",
        target="₹3,720.00",
        rr="3.00 R",
        pos_size="33 Shares (₹1,000 Risk)",
        model_ver="phase9-logistic-v1 (cal: cal-isotonic-v1)",
    )

    # Rejection Audit Section
    y += 330
    draw_rounded_rect(ctx, 30, y, width - 60, 200, 10)
    ctx.set_source_rgb(*hex_to_rgb("#090a10"))
    ctx.fill_preserve()
    ctx.set_source_rgb(*hex_to_rgb("#1e202f"))
    ctx.set_line_width(1)
    ctx.stroke()

    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(12)
    ctx.set_source_rgb(*hex_to_rgb("#cbd5e1"))
    ctx.move_to(48, y + 26)
    ctx.show_text("UNIVERSE EVALUATION & REJECTION AUDIT (3 EXCLUDED SYMBOLS)")

    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
    ctx.set_font_size(10)
    ctx.set_source_rgb(*hex_to_rgb("#94a3b8"))
    ctx.move_to(48, y + 42)
    ctx.show_text("Complete transparent audit explaining why remaining stocks failed model, strategy, or risk qualification gates.")

    # Rejection Cards Grid
    rej_items = [
        ("ITC", "ITC Limited", "STRATEGY_NO_TRADE", "Strategy direction is NO_TRADE; Stand aside, no directional breakout or momentum setup."),
        ("INFY", "Infosys Ltd", "RISK_CHECK_FAILED", "Risk status is REJECTED: Daily maximum loss ceiling reached (₹2,000 threshold)."),
        ("HDFCBANK", "HDFC Bank Ltd", "STALE_MARKET_DATA", "Data age (400s) exceeds the maximum allowed freshness window (300s)."),
    ]
    col_w = (width - 60 - 40 - 24) / 3
    for j, (r_sym, r_co, r_code, r_desc) in enumerate(rej_items):
        rx = 48 + j * (col_w + 12)
        ry = y + 56
        draw_rounded_rect(ctx, rx, ry, col_w, 126, 8)
        ctx.set_source_rgb(*hex_to_rgb("#0e0f17"))
        ctx.fill_preserve()
        ctx.set_source_rgb(*hex_to_rgb("#1c1d29"))
        ctx.stroke()

        ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        ctx.set_font_size(13)
        ctx.set_source_rgb(*hex_to_rgb("#ffffff"))
        ctx.move_to(rx + 12, ry + 24)
        ctx.show_text(r_sym)

        ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
        ctx.set_font_size(10)
        ctx.set_source_rgb(*hex_to_rgb("#94a3b8"))
        ctx.move_to(rx + 12, ry + 38)
        ctx.show_text(r_co)

        # Code badge
        draw_rounded_rect(ctx, rx + col_w - 140, ry + 12, 130, 20, 4)
        ctx.set_source_rgba(1.0, 0.23, 0.31, 0.15)
        ctx.fill_preserve()
        ctx.set_source_rgba(1.0, 0.23, 0.31, 0.4)
        ctx.stroke()
        ctx.select_font_face("Monospace", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        ctx.set_font_size(8.5)
        ctx.set_source_rgb(*hex_to_rgb("#ff3b4e"))
        ctx.move_to(rx + col_w - 135, ry + 25)
        ctx.show_text(r_code)

        # Description
        ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
        ctx.set_font_size(10)
        ctx.set_source_rgb(*hex_to_rgb("#94a3b8"))
        # Simple word wrap
        words = r_desc.split()
        line = ""
        line_y = ry + 62
        for w in words:
            if len(line + " " + w) > 42:
                ctx.move_to(rx + 12, line_y)
                ctx.show_text(line)
                line = w
                line_y += 15
            else:
                line = (line + " " + w).strip()
        if line:
            ctx.move_to(rx + 12, line_y)
            ctx.show_text(line)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    surface.write_to_png(str(output_path))


def draw_candidate_card(
    ctx: cairo.Context,
    x: float,
    y: float,
    w: float,
    rank: int,
    rank_badge: str,
    rank_badge_bg: tuple[float, float, float, float],
    rank_badge_border: str,
    rank_badge_fg: str,
    symbol: str,
    company: str,
    direction: str,
    score: str,
    score_meaning: str,
    price: str,
    freshness: str,
    rationale: str,
    p_long: str,
    p_short: str,
    p_noedge: str,
    p_long_val: float,
    p_short_val: float,
    p_noedge_val: float,
    conf: str,
    entry: str,
    stop: str,
    target: str,
    rr: str,
    pos_size: str,
    model_ver: str,
) -> None:
    draw_rounded_rect(ctx, x, y, w, 315, 12)
    ctx.set_source_rgb(*hex_to_rgb("#0d0e16"))
    ctx.fill_preserve()
    ctx.set_source_rgb(*hex_to_rgb("#1e202f"))
    ctx.set_line_width(1)
    ctx.stroke()

    # Rank Badge
    draw_rounded_rect(ctx, x + 18, y + 16, 175, 26, 13)
    ctx.set_source_rgba(*rank_badge_bg)
    ctx.fill_preserve()
    ctx.set_source_rgb(*hex_to_rgb(rank_badge_border))
    ctx.stroke()
    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(10.5)
    ctx.set_source_rgb(*hex_to_rgb(rank_badge_fg))
    ctx.move_to(x + 28, y + 33)
    ctx.show_text(rank_badge)

    # Symbol & Direction
    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(17)
    ctx.set_source_rgb(*hex_to_rgb("#ffffff"))
    ctx.move_to(x + 205, y + 35)
    ctx.show_text(symbol)

    draw_rounded_rect(ctx, x + 310, y + 17, 70, 24, 6)
    dir_col = "#10b981" if direction == "LONG" else "#ff3b4e"
    ctx.set_source_rgba(*(hex_to_rgb(dir_col) + (0.15,)))
    ctx.fill_preserve()
    ctx.set_source_rgb(*hex_to_rgb(dir_col))
    ctx.stroke()
    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(10)
    ctx.set_source_rgb(*hex_to_rgb(dir_col))
    ctx.move_to(x + 322, y + 33)
    ctx.show_text(direction)

    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
    ctx.set_font_size(11)
    ctx.set_source_rgb(*hex_to_rgb("#94a3b8"))
    ctx.move_to(x + 18, y + 60)
    ctx.show_text(company + "  ·  NSE Equity  ·  " + model_ver)

    # Score Box
    draw_rounded_rect(ctx, x + w - 310, y + 14, 130, 48, 8)
    ctx.set_source_rgb(*hex_to_rgb("#06070a"))
    ctx.fill_preserve()
    ctx.set_source_rgb(*hex_to_rgb("#232538"))
    ctx.stroke()
    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(9)
    ctx.set_source_rgb(*hex_to_rgb("#94a3b8"))
    ctx.move_to(x + w - 300, y + 29)
    ctx.show_text("COMPOSITE SCORE")
    ctx.set_font_size(18)
    ctx.set_source_rgb(*hex_to_rgb("#ffd60a"))
    ctx.move_to(x + w - 300, y + 52)
    ctx.show_text(score)

    # Price & Freshness
    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(20)
    ctx.set_source_rgb(*hex_to_rgb("#ffffff"))
    ctx.move_to(x + w - 160, y + 36)
    ctx.show_text(price)
    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
    ctx.set_font_size(9.5)
    ctx.set_source_rgb(*hex_to_rgb("#10b981"))
    ctx.move_to(x + w - 160, y + 54)
    ctx.show_text("● " + freshness)

    # Selection Rationale Box
    draw_rounded_rect(ctx, x + 18, y + 74, w - 36, 46, 6)
    ctx.set_source_rgba(0.06, 0.72, 0.51, 0.08)
    ctx.fill_preserve()
    ctx.set_source_rgba(0.06, 0.72, 0.51, 0.3)
    ctx.stroke()
    # Left green bar
    ctx.rectangle(x + 18, y + 74, 4, 46)
    ctx.set_source_rgb(*hex_to_rgb("#10b981"))
    ctx.fill()

    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(9.5)
    ctx.set_source_rgb(*hex_to_rgb("#10b981"))
    ctx.move_to(x + 30, y + 89)
    ctx.show_text("🎯 SELECTION RATIONALE & THESIS")

    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
    ctx.set_font_size(10)
    ctx.set_source_rgb(*hex_to_rgb("#e2e8f0"))
    ctx.move_to(x + 30, y + 107)
    ctx.show_text(rationale)

    # 4 Decision Pillars Grid
    py = y + 130
    pillars = [
        ("MODEL PREDICTION", "↑ " + direction + " Advantage", "#10b981" if direction == "LONG" else "#ff3b4e"),
        ("MODEL CONFIDENCE", conf, "#ffd60a"),
        ("STRATEGY STATUS", "BUY_SETUP" if direction == "LONG" else "SELL_SETUP", "#10b981" if direction == "LONG" else "#ff3b4e"),
        ("RISK ENGINE STATUS", "✓ APPROVED (Risk Limits Passed)", "#10b981"),
    ]
    col_w = (w - 36 - 36) / 4
    for k, (plbl, pval, pcol) in enumerate(pillars):
        px = x + 18 + k * (col_w + 12)
        draw_rounded_rect(ctx, px, py, col_w, 42, 6)
        ctx.set_source_rgb(*hex_to_rgb("#090a10"))
        ctx.fill_preserve()
        ctx.set_source_rgb(*hex_to_rgb("#1b1c28"))
        ctx.stroke()
        ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        ctx.set_font_size(8.5)
        ctx.set_source_rgb(*hex_to_rgb("#94a3b8"))
        ctx.move_to(px + 8, py + 16)
        ctx.show_text(plbl)
        ctx.set_font_size(10.5)
        ctx.set_source_rgb(*hex_to_rgb(pcol))
        ctx.move_to(px + 8, py + 33)
        ctx.show_text(pval)

    # Probability Bar
    by = py + 52
    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(8.5)
    ctx.set_source_rgb(*hex_to_rgb("#94a3b8"))
    ctx.move_to(x + 18, by + 10)
    ctx.show_text("PREDICTION PROBABILITIES WITH ACTUAL CLASS LABELS")

    # Bar track
    track_y = by + 16
    track_w = w - 36
    draw_rounded_rect(ctx, x + 18, track_y, track_w, 10, 5)
    ctx.set_source_rgb(*hex_to_rgb("#141520"))
    ctx.fill()

    # Long segment
    w_long = track_w * p_long_val
    draw_rounded_rect(ctx, x + 18, track_y, w_long, 10, 5)
    ctx.set_source_rgb(*hex_to_rgb("#10b981"))
    ctx.fill()

    # Short segment
    w_short = track_w * p_short_val
    ctx.rectangle(x + 18 + w_long, track_y, w_short, 10)
    ctx.set_source_rgb(*hex_to_rgb("#ff3b4e"))
    ctx.fill()

    # No-edge segment
    w_noedge = track_w * p_noedge_val
    draw_rounded_rect(ctx, x + 18 + w_long + w_short, track_y, w_noedge, 10, 5)
    ctx.set_source_rgb(*hex_to_rgb("#64748b"))
    ctx.fill()

    # Prob legend
    ctx.select_font_face("Monospace", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
    ctx.set_font_size(9)
    ctx.set_source_rgb(*hex_to_rgb("#10b981"))
    ctx.move_to(x + 18, track_y + 22)
    ctx.show_text("● Long Success (Bullish): " + p_long)

    ctx.set_source_rgb(*hex_to_rgb("#ff3b4e"))
    ctx.move_to(x + 280, track_y + 22)
    ctx.show_text("● Short Success (Bearish): " + p_short)

    ctx.set_source_rgb(*hex_to_rgb("#94a3b8"))
    ctx.move_to(x + 550, track_y + 22)
    ctx.show_text("● No Edge (Neutral / Stand Aside): " + p_noedge)

    # Trading Plan Levels
    ly = track_y + 30
    draw_rounded_rect(ctx, x + 18, ly, w - 36, 40, 6)
    ctx.set_source_rgb(*hex_to_rgb("#090a10"))
    ctx.fill_preserve()
    ctx.set_source_rgb(*hex_to_rgb("#232538"))
    ctx.stroke()

    plan_items = [
        ("ENTRY", entry),
        ("STOP-LOSS", stop),
        ("TARGET", target),
        ("RISK/REWARD", rr),
        ("POSITION SIZE", pos_size),
    ]
    p_col_w = (w - 36) / 5
    for m, (pl_lbl, pl_val) in enumerate(plan_items):
        plx = x + 18 + m * p_col_w
        ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        ctx.set_font_size(8)
        ctx.set_source_rgb(*hex_to_rgb("#94a3b8"))
        ctx.move_to(plx + 12, ly + 15)
        ctx.show_text(pl_lbl)
        ctx.set_font_size(11)
        ctx.set_source_rgb(*hex_to_rgb("#ffd60a" if "R" in pl_val else "#ffffff"))
        ctx.move_to(plx + 12, ly + 31)
        ctx.show_text(pl_val)


def render_no_opportunity_dashboard(output_path: Path) -> None:
    width = 1260
    height = 760
    surface = cairo.ImageSurface(cairo.FORMAT_ARGB32, width, height)
    ctx = cairo.Context(surface)

    # Background
    ctx.set_source_rgb(*hex_to_rgb("#050608"))
    ctx.paint()

    draw_header_nav(ctx, width)

    y = 80
    # Top 3 Header Banner
    draw_rounded_rect(ctx, 30, y, width - 60, 60, 10)
    ctx.set_source_rgb(*hex_to_rgb("#10121a"))
    ctx.fill_preserve()
    ctx.set_source_rgb(*hex_to_rgb("#232538"))
    ctx.set_line_width(1)
    ctx.stroke()

    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(15)
    ctx.set_source_rgb(*hex_to_rgb("#ffd60a"))
    ctx.move_to(50, y + 26)
    ctx.show_text("🎯 TOP 3 INTRADAY PICKS  ")
    ctx.set_font_size(12)
    ctx.set_source_rgb(*hex_to_rgb("#f87171"))
    ctx.show_text("NO QUALIFIED INTRADAY OPPORTUNITY")

    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
    ctx.set_font_size(11)
    ctx.set_source_rgb(*hex_to_rgb("#94a3b8"))
    ctx.move_to(50, y + 46)
    ctx.show_text("DECISION TIME: ")
    ctx.set_source_rgb(*hex_to_rgb("#ffffff"))
    ctx.show_text("2026-10-31 10:05:00 IST    ")
    ctx.set_source_rgb(*hex_to_rgb("#94a3b8"))
    ctx.show_text("UNIVERSE: ")
    ctx.set_source_rgb(*hex_to_rgb("#ffd60a"))
    ctx.show_text("5 Symbols Evaluated    ")
    ctx.set_source_rgb(*hex_to_rgb("#94a3b8"))
    ctx.show_text("QUALIFIED: ")
    ctx.set_source_rgb(*hex_to_rgb("#f87171"))
    ctx.show_text("0 Qualified (Standing Aside)")

    # Executive metrics grid
    y += 74
    metric_labels = [
        ("TOTAL SCANNED", "5", "Universe Stocks", "#ffffff", "#3b82f6"),
        ("VALID OPPORTUNITIES", "0", "Standing Aside", "#94a3b8", "#64748b"),
        ("NO-EDGE SYMBOLS", "3", "No Directional Edge", "#94a3b8", "#64748b"),
        ("RISK-BLOCKED", "1", "Halted by Risk Engine", "#ff3b4e", "#ff3b4e"),
        ("STALE DATA", "1", "> 300s Age Check", "#f59e0b", "#f59e0b"),
        ("VIRTUAL ORDERS", "0", "Preserving Capital", "#ffd60a", "#ffd60a"),
    ]
    card_w = (width - 60 - 50) / 6
    for i, (lbl, val, sub, col, bar_col) in enumerate(metric_labels):
        mx = 30 + i * (card_w + 10)
        draw_rounded_rect(ctx, mx, y, card_w, 64, 8)
        ctx.set_source_rgb(*hex_to_rgb("#0b0c13"))
        ctx.fill_preserve()
        ctx.set_source_rgb(*hex_to_rgb("#1c1d2a"))
        ctx.stroke()

        # Top color accent
        ctx.rectangle(mx + 6, y, card_w - 12, 2.5)
        ctx.set_source_rgb(*hex_to_rgb(bar_col))
        ctx.fill()

        ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        ctx.set_font_size(9)
        ctx.set_source_rgb(*hex_to_rgb("#94a3b8"))
        ctx.move_to(mx + 10, y + 20)
        ctx.show_text(lbl)

        ctx.set_font_size(20)
        ctx.set_source_rgb(*hex_to_rgb(col))
        ctx.move_to(mx + 10, y + 44)
        ctx.show_text(val)

        ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
        ctx.set_font_size(9)
        ctx.set_source_rgb(*hex_to_rgb("#64748b"))
        ctx.move_to(mx + 10, y + 56)
        ctx.show_text(sub)

    # Big NO QUALIFIED INTRADAY OPPORTUNITY Banner
    y += 82
    draw_rounded_rect(ctx, 30, y, width - 60, 210, 14)
    ctx.set_source_rgb(*hex_to_rgb("#180d12"))
    ctx.fill_preserve()
    ctx.set_source_rgb(*hex_to_rgb("#7f1d1d"))
    ctx.set_line_width(1.5)
    ctx.stroke()

    # Shield Icon
    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
    ctx.set_font_size(36)
    ctx.move_to(width / 2 - 20, y + 50)
    ctx.show_text("🛡️")

    # Title
    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(21)
    ctx.set_source_rgb(*hex_to_rgb("#f87171"))
    title_text = "NO QUALIFIED INTRADAY OPPORTUNITY"
    ext = ctx.text_extents(title_text)
    ctx.move_to((width - ext.width) / 2, y + 90)
    ctx.show_text(title_text)

    # Explanation Paragraph
    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
    ctx.set_font_size(12)
    ctx.set_source_rgb(*hex_to_rgb("#cbd5e1"))
    p1 = "The quantitative selection engine evaluated 5 stock(s) across the universe. Zero candidates satisfied all mandatory gates:"
    p2 = "model predictive edge (≥50% directional probability over neutral), positive risk/reward (≥1.00R), valid order geometry, and risk engine clearance."
    p3 = "Antigravity preserves capital by enforcing quality over quantity: standing aside is a valid and protective trading decision."

    for offset_y, p in [(120, p1), (138, p2), (156, p3)]:
        ext_p = ctx.text_extents(p)
        ctx.move_to((width - ext_p.width) / 2, y + offset_y)
        ctx.show_text(p)

    # Safety Pills at bottom of banner
    pills = [
        "PREDICTIVE EDGE GATE: ≥50% OVER NEUTRAL",
        "MINIMUM EFFICIENCY: ≥1.00R",
        "SELECTION RULE: QUALITY OVER QUANTITY",
    ]
    pill_y = y + 172
    total_pill_w = len(pills) * 240 + 20
    start_pill_x = (width - total_pill_w) / 2
    for idx, pill_txt in enumerate(pills):
        plx = start_pill_x + idx * 250
        draw_rounded_rect(ctx, plx, pill_y, 240, 24, 12)
        ctx.set_source_rgb(*hex_to_rgb("#23151b"))
        ctx.fill_preserve()
        ctx.set_source_rgb(*hex_to_rgb("#451a24"))
        ctx.stroke()
        ctx.select_font_face("Monospace", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        ctx.set_font_size(8.5)
        ctx.set_source_rgb(*hex_to_rgb("#fca5a5"))
        ctx.move_to(plx + 12, pill_y + 16)
        ctx.show_text(pill_txt)

    # Rejection Audit Section
    y += 230
    draw_rounded_rect(ctx, 30, y, width - 60, 240, 10)
    ctx.set_source_rgb(*hex_to_rgb("#090a10"))
    ctx.fill_preserve()
    ctx.set_source_rgb(*hex_to_rgb("#1e202f"))
    ctx.set_line_width(1)
    ctx.stroke()

    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
    ctx.set_font_size(12)
    ctx.set_source_rgb(*hex_to_rgb("#cbd5e1"))
    ctx.move_to(48, y + 26)
    ctx.show_text("UNIVERSE EVALUATION & REJECTION AUDIT (5 EXCLUDED SYMBOLS)")

    ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
    ctx.set_font_size(10)
    ctx.set_source_rgb(*hex_to_rgb("#94a3b8"))
    ctx.move_to(48, y + 42)
    ctx.show_text("Complete transparent audit explaining why remaining stocks failed model, strategy, or risk qualification gates.")

    rej_items_5 = [
        ("RELIANCE", "Reliance Industries Ltd", "INSUFFICIENT_PREDICTIVE_EDGE", "Bullish model probability (42.0%) lacks statistical edge over neutral (45.0%)."),
        ("TCS", "Tata Consultancy Services Ltd", "INSUFFICIENT_PREDICTIVE_EDGE", "Bearish model probability (44.0%) lacks statistical edge over neutral (40.0%)."),
        ("ITC", "ITC Limited", "STRATEGY_NO_TRADE", "Strategy direction is NO_TRADE; Stand aside, no directional breakout setup."),
        ("INFY", "Infosys Ltd", "RISK_CHECK_FAILED", "Risk status is REJECTED: Daily maximum loss ceiling reached (₹2,000 threshold)."),
        ("HDFCBANK", "HDFC Bank Ltd", "STALE_MARKET_DATA", "Data age (400s) exceeds the maximum allowed freshness window (300s)."),
    ]
    card_w5 = (width - 60 - 40 - 40) / 5
    for j, (r_sym, r_co, r_code, r_desc) in enumerate(rej_items_5):
        rx = 48 + j * (card_w5 + 10)
        ry = y + 56
        draw_rounded_rect(ctx, rx, ry, card_w5, 160, 8)
        ctx.set_source_rgb(*hex_to_rgb("#0e0f17"))
        ctx.fill_preserve()
        ctx.set_source_rgb(*hex_to_rgb("#1c1d29"))
        ctx.stroke()

        ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        ctx.set_font_size(12)
        ctx.set_source_rgb(*hex_to_rgb("#ffffff"))
        ctx.move_to(rx + 10, ry + 22)
        ctx.show_text(r_sym)

        ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
        ctx.set_font_size(9)
        ctx.set_source_rgb(*hex_to_rgb("#94a3b8"))
        ctx.move_to(rx + 10, ry + 36)
        ctx.show_text(r_co[:20] + ("..." if len(r_co) > 20 else ""))

        # Code badge
        draw_rounded_rect(ctx, rx + 10, ry + 46, card_w5 - 20, 18, 4)
        ctx.set_source_rgba(1.0, 0.23, 0.31, 0.15)
        ctx.fill_preserve()
        ctx.set_source_rgba(1.0, 0.23, 0.31, 0.4)
        ctx.stroke()
        ctx.select_font_face("Monospace", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_BOLD)
        ctx.set_font_size(7.5)
        ctx.set_source_rgb(*hex_to_rgb("#ff3b4e"))
        ctx.move_to(rx + 14, ry + 59)
        ctx.show_text(r_code[:22])

        # Description
        ctx.select_font_face("Sans", cairo.FONT_SLANT_NORMAL, cairo.FONT_WEIGHT_NORMAL)
        ctx.set_font_size(9)
        ctx.set_source_rgb(*hex_to_rgb("#94a3b8"))
        words = r_desc.split()
        line = ""
        line_y = ry + 82
        for w in words:
            if len(line + " " + w) > 26:
                ctx.move_to(rx + 10, line_y)
                ctx.show_text(line)
                line = w
                line_y += 13
            else:
                line = (line + " " + w).strip()
        if line:
            ctx.move_to(rx + 10, line_y)
            ctx.show_text(line)

    output_path.parent.mkdir(parents=True, exist_ok=True)
    surface.write_to_png(str(output_path))


def main() -> None:
    screenshots_dir = Path("docs/screenshots")
    screenshots_dir.mkdir(parents=True, exist_ok=True)

    picks_path = screenshots_dir / "top_3_intraday_picks_dashboard.png"
    no_opp_path = screenshots_dir / "top_3_no_opportunity_dashboard.png"

    render_top_3_picks_dashboard(picks_path)
    print(f"Rendered: {picks_path}")

    render_no_opportunity_dashboard(no_opp_path)
    print(f"Rendered: {no_opp_path}")


if __name__ == "__main__":
    main()
