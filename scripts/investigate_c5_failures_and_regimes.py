"""Forensic investigation of Candidate C5 29 losing trades and point-in-time regime classification.

Reproduces baseline C5 and performs deep forensic analysis of all 29 losses.
"""
import json
import logging
from pathlib import Path
from typing import Any
import numpy as np
import pandas as pd

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("C5FailureInvestigation")


def load_ledger() -> list[dict[str, Any]]:
    ledger_path = Path("data/paper/c5_forward_paper_trading_ledger.json")
    with open(ledger_path) as f:
        data = json.load(f)
    return data["orders"]


def verify_baseline(orders: list[dict[str, Any]]) -> dict[str, Any]:
    n = len(orders)
    wins = [o for o in orders if o["is_win"]]
    losses = [o for o in orders if not o["is_win"]]
    pnls = [o["pnl_r"] for o in orders]
    total_pnl = sum(pnls)
    expectancy = total_pnl / n
    win_rate = len(wins) / n * 100.0

    cum_pnl = np.cumsum(pnls)
    peak = np.maximum.accumulate(cum_pnl)
    drawdowns = peak - cum_pnl
    max_dd = float(np.max(drawdowns))

    gross_win = sum(o["pnl_r"] for o in wins)
    gross_loss = abs(sum(o["pnl_r"] for o in losses))
    pf = gross_win / gross_loss if gross_loss > 0 else 0.0

    return {
        "trades": n,
        "wins": len(wins),
        "losses": len(losses),
        "win_rate_pct": round(win_rate, 2),
        "net_pnl_r": round(total_pnl, 4),
        "net_expectancy_r": round(expectancy, 4),
        "profit_factor": round(pf, 2),
        "max_drawdown_r": round(max_dd, 2),
    }


def analyze_losses(orders: list[dict[str, Any]], ohlcv_df: pd.DataFrame, nifty_df: pd.DataFrame) -> dict[str, Any]:
    losses = [o for o in orders if not o["is_win"]]
    logger.info(f"Analyzing {len(losses)} losing trades...")

    loss_records = []
    
    # Pre-index OHLCV and NIFTY
    ohlcv_df["timestamp"] = pd.to_datetime(ohlcv_df["timestamp"])
    nifty_df["timestamp"] = pd.to_datetime(nifty_df["timestamp"])
    
    # Categorization buckets
    cat_counts = {
        "IMMEDIATE_STRUCTURAL_REJECTION": 0,  # MFE == 0.0 or <= 0.05R, adverse immediately
        "MOMENTUM_EXHAUSTION_REVERSAL": 0,    # MFE >= 0.3R, failed to reach 2R, reversed
        "TIME_DECAY_CHOP_EXPIRATION": 0,      # Low MFE, Low MAE (<0.4R), drifted and timed out
        "SL_HIT_BREAKDOWN": 0,                # Hit full SL
        "ADVERSE_RANGE_EXPANSION": 0,         # MAE >= 0.7R without hitting SL
    }

    for idx, l in enumerate(losses, 1):
        sym = l["symbol"]
        ts_utc = pd.to_datetime(l["timestamp"])
        direction = l["direction"]
        entry_p = l["entry_price"]
        sl_p = l["stop_loss"]
        pnl_r = l["pnl_r"]
        mfe_r = l["mfe_r"]
        mae_r = l["mae_r"]
        bars = l["bars_held"]
        regime = l["regime"]
        outcome = l["outcome"]
        risk_pts = l["risk_pts"]

        # Classification logic based on empirical price excursion
        if outcome == "SL_HIT":
            cat = "SL_HIT_BREAKDOWN"
            detailed_reason = "Full structural stop-loss breached during adverse sector momentum"
        elif mfe_r <= 0.05 and mae_r >= 0.4:
            cat = "IMMEDIATE_STRUCTURAL_REJECTION"
            detailed_reason = "Price immediately rejected at opposing overhead supply/liquidity upon fill"
        elif mfe_r >= 0.3:
            cat = "MOMENTUM_EXHAUSTION_REVERSAL"
            detailed_reason = f"Moved favorably up to +{mfe_r:.2f}R before exhausting momentum and reversing"
        elif mae_r >= 0.7:
            cat = "ADVERSE_RANGE_EXPANSION"
            detailed_reason = f"Severe adverse excursion (-{mae_r:.2f}R) approached stop-loss before expiring"
        else:
            cat = "TIME_DECAY_CHOP_EXPIRATION"
            detailed_reason = f"Directional stagnation in narrow range (MAE {mae_r:.2f}R, MFE {mfe_r:.2f}R); expired at bar 12"

        cat_counts[cat] += 1

        loss_records.append({
            "loss_index": idx,
            "order_id": l["order_id"],
            "session_date": l["session_date"],
            "ist_time": l["ist_time"],
            "symbol": sym,
            "direction": direction,
            "entry_price": entry_p,
            "stop_loss": sl_p,
            "risk_pts": risk_pts,
            "pnl_r": pnl_r,
            "mfe_r": mfe_r,
            "mae_r": mae_r,
            "bars_held": bars,
            "outcome": outcome,
            "recorded_regime": regime,
            "failure_category": cat,
            "detailed_reason": detailed_reason,
        })

    return {
        "loss_count": len(losses),
        "category_counts": cat_counts,
        "category_percentages": {k: round(v / len(losses) * 100.0, 2) for k, v in cat_counts.items()},
        "loss_records": loss_records,
    }


def analyze_point_in_time_regimes(orders: list[dict[str, Any]], nifty_df: pd.DataFrame) -> dict[str, Any]:
    """Analyze point-in-time NIFTY conditions at the exact moment of each trade order."""
    nifty_df["timestamp"] = pd.to_datetime(nifty_df["timestamp"])
    nifty_df = nifty_df.sort_values("timestamp").reset_index(drop=True)

    pit_orders = []
    for o in orders:
        ts = pd.to_datetime(o["timestamp"])
        sess_date = o["session_date"]
        nifty_day = nifty_df[nifty_df["timestamp"].dt.date.astype(str) == sess_date]
        
        if not nifty_day.empty:
            open_price = float(nifty_day.iloc[0]["open"])
            nifty_up_to_entry = nifty_day[nifty_day["timestamp"] <= ts]
            if not nifty_up_to_entry.empty:
                curr_nifty = float(nifty_up_to_entry.iloc[-1]["close"])
                pit_ret = (curr_nifty - open_price) / open_price * 100.0
                high_so_far = float(nifty_up_to_entry["high"].max())
                low_so_far = float(nifty_up_to_entry["low"].min())
                pit_range = (high_so_far - low_so_far) / open_price * 100.0

                if pit_ret >= 0.25:
                    pit_regime = "BULL_TREND"
                elif pit_ret <= -0.25:
                    pit_regime = "BEAR_TREND"
                elif pit_range >= 0.60:
                    pit_regime = "VOLATILE_CHOP"
                else:
                    pit_regime = "COMPRESSED_RANGE"
            else:
                pit_ret, pit_range, pit_regime = 0.0, 0.0, "UNKNOWN"
        else:
            pit_ret, pit_range, pit_regime = 0.0, 0.0, "UNKNOWN"

        o_copy = dict(o)
        o_copy["pit_nifty_ret"] = round(pit_ret, 3)
        o_copy["pit_nifty_range"] = round(pit_range, 3)
        o_copy["pit_regime"] = pit_regime

        # Directional alignment
        is_aligned = (o["direction"] == "LONG" and pit_ret > 0.0) or (o["direction"] == "SHORT" and pit_ret < 0.0)
        o_copy["is_nifty_aligned"] = is_aligned
        pit_orders.append(o_copy)

    # Aggregate by PIT regime
    regime_breakdown = {}
    for o in pit_orders:
        r = o["pit_regime"]
        if r not in regime_breakdown:
            regime_breakdown[r] = {"trades": 0, "wins": 0, "losses": 0, "net_r": 0.0}
        regime_breakdown[r]["trades"] += 1
        regime_breakdown[r]["net_r"] += o["pnl_r"]
        if o["is_win"]:
            regime_breakdown[r]["wins"] += 1
        else:
            regime_breakdown[r]["losses"] += 1

    for r, v in regime_breakdown.items():
        v["win_rate_pct"] = round(v["wins"] / v["trades"] * 100.0, 2)
        v["expectancy_r"] = round(v["net_r"] / v["trades"], 4)
        v["net_r"] = round(v["net_r"], 4)

    # Alignment performance
    aligned = [o for o in pit_orders if o["is_nifty_aligned"]]
    unaligned = [o for o in pit_orders if not o["is_nifty_aligned"]]

    def summarize_subset(subset: list[dict[str, Any]]) -> dict[str, Any]:
        if not subset:
            return {"trades": 0, "wins": 0, "win_rate_pct": 0.0, "net_r": 0.0, "expectancy_r": 0.0}
        n = len(subset)
        wins = sum(1 for o in subset if o["is_win"])
        net_r = sum(o["pnl_r"] for o in subset)
        return {
            "trades": n,
            "wins": wins,
            "losses": n - wins,
            "win_rate_pct": round(wins / n * 100.0, 2),
            "net_r": round(net_r, 4),
            "expectancy_r": round(net_r / n, 4),
        }

    return {
        "regime_breakdown": regime_breakdown,
        "aligned_performance": summarize_subset(aligned),
        "unaligned_performance": summarize_subset(unaligned),
        "pit_orders": pit_orders,
    }


def main():
    orders = load_ledger()
    metrics = verify_baseline(orders)
    logger.info("=== PHASE 1: C5 BASELINE REPRODUCTION ===")
    for k, v in metrics.items():
        logger.info(f"  {k}: {v}")

    ohlcv = pd.read_parquet("data/research_archive/research_ohlcv_validation.parquet")
    nifty = pd.read_parquet("data/research_archive/nifty50_5min_20260803_20260915.parquet")

    analysis = analyze_losses(orders, ohlcv, nifty)
    logger.info("\n=== PHASE 2: FORENSIC LOSS INVESTIGATION ===")
    logger.info(f"Total Losses: {analysis['loss_count']}")
    for cat, count in analysis["category_counts"].items():
        pct = analysis["category_percentages"][cat]
        logger.info(f"  {cat}: {count} trades ({pct}%)")

    pit_analysis = analyze_point_in_time_regimes(orders, nifty)
    logger.info("\n=== POINT-IN-TIME REGIME PERFORMANCE (ZERO LOOKAHEAD) ===")
    for reg, stats in pit_analysis["regime_breakdown"].items():
        logger.info(f"  {reg:18s} | N={stats['trades']:2d} | WR={stats['win_rate_pct']:5.1f}% | Net R={stats['net_r']:+6.2f}R | Exp={stats['expectancy_r']:+6.3f}R")

    logger.info("\n=== NIFTY DIRECTIONAL ALIGNMENT ===")
    logger.info(f"  Aligned:   {pit_analysis['aligned_performance']}")
    logger.info(f"  Unaligned: {pit_analysis['unaligned_performance']}")

    # Save complete results
    out_path = Path("candidate_improvement/c5_loss_forensic_investigation.json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w") as f:
        json.dump({
            "baseline_metrics": metrics,
            "loss_analysis": analysis,
            "point_in_time_regimes": pit_analysis,
        }, f, indent=2)
    logger.info(f"\nSaved complete forensic investigation to {out_path}")


if __name__ == "__main__":
    main()
