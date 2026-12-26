"""Phase 3 & Phase 4: Point-in-Time Regime Intelligence & Independent Challenger Experiments (C6 - C9).

Evaluates:
- C5: Frozen Champion Dual Leaders Benchmark (Preserved untouched)
- C6: Regime Eligibility (Blocks entries during Point-in-Time BEAR_TREND)
- C7: Structural Obstacle Clearance (Requires clearance >= 2.0R to nearest opposing zone)
- C8: Afternoon Entry Restriction (Blocks new entries at or after 13:00 IST)
- C9: Combined Challenger (Applies C6 + C7 + C8 filters with isolated reason codes)

Guarantees:
- Zero mutation of C5 specification or active production champion.
- Purely point-in-time data usage with zero lookahead.
- Isolated experiment directories, specs, fingerprints, and trade/counterfactual ledgers.
- Rigorous statistical controls: 10,000 block bootstrap, Holm-Bonferroni correction, out-of-sample folds.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
import hashlib
import json
import logging
from pathlib import Path
import sys
from typing import Any, Mapping, Sequence

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import numpy as np
import pandas as pd

from trading.market_structure.regime_classifier import (
    MarketRegimeLabel,
    PointInTimeRegimeClassifier,
    PointInTimeRegimeResult,
    RegimeClassificationConfig,
)
from trading.market_structure.zone_detection import SupportResistanceDetector

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("C6_C9_ResearchEngine")

EXPECTED_C5_SPEC_SHA256 = "ea1ed09a75446ab7ec93225984cc24e0a578bb4f0edc3d4019de8d2eaf5d63df"
DATASET_PATH = Path("data/research_archive/research_ohlcv_validation.parquet")
NIFTY_PATH = Path("data/research_archive/nifty50_5min_20260803_20260915.parquet")
C5_LEDGER_PATH = Path("data/paper/c5_forward_paper_trading_ledger.json")
EXPERIMENTS_BASE_DIR = Path("candidate_improvement/experiments")


def verify_c5_benchmark() -> dict[str, Any]:
    """Verify that Candidate C5 benchmark specification is 100% frozen and intact."""
    c5_spec_file = Path("candidate_improvement/candidate_c5_frozen_spec.json")
    if not c5_spec_file.exists():
        raise FileNotFoundError("C5 frozen spec not found.")
    
    with open(c5_spec_file) as f:
        spec = json.load(f)
    
    spec_copy = {k: v for k, v in spec.items() if k != "spec_sha256"}
    recomputed_hash = hashlib.sha256(json.dumps(spec_copy, sort_keys=True).encode("utf-8")).hexdigest()
    
    if recomputed_hash != EXPECTED_C5_SPEC_SHA256:
        raise ValueError(f"C5 Spec hash mismatch! Expected {EXPECTED_C5_SPEC_SHA256}, got {recomputed_hash}")
    
    logger.info("Phase 0: Frozen C5 Benchmark verified with SHA-256: %s", recomputed_hash)
    return spec


def load_c5_orders() -> list[dict[str, Any]]:
    with open(C5_LEDGER_PATH) as f:
        data = json.load(f)
    return data["orders"]


def compute_metrics(trades: list[dict[str, Any]], name: str) -> dict[str, Any]:
    """Compute standard quantitative trading performance metrics."""
    if not trades:
        return {
            "name": name,
            "trade_count": 0,
            "win_count": 0,
            "loss_count": 0,
            "win_rate_pct": 0.0,
            "net_pnl_r": 0.0,
            "net_expectancy_r": 0.0,
            "profit_factor": 0.0,
            "max_drawdown_r": 0.0,
            "avg_win_r": 0.0,
            "avg_loss_r": 0.0,
            "avg_mfe_r": 0.0,
            "avg_mae_r": 0.0,
            "avg_bars_held": 0.0,
            "expiration_rate_pct": 0.0,
        }

    n = len(trades)
    wins = [t for t in trades if t["is_win"]]
    losses = [t for t in trades if not t["is_win"]]
    pnls = [t["pnl_r"] for t in trades]
    total_pnl = sum(pnls)
    expectancy = total_pnl / n
    win_rate = len(wins) / n * 100.0

    gross_profit = sum(t["pnl_r"] for t in wins)
    gross_loss = abs(sum(t["pnl_r"] for t in losses))
    profit_factor = gross_profit / max(0.001, gross_loss) if gross_loss > 0 else 999.0

    cum_pnl = np.cumsum(pnls)
    peak = np.maximum.accumulate(cum_pnl)
    drawdowns = peak - cum_pnl
    max_dd = float(np.max(drawdowns)) if len(drawdowns) > 0 else 0.0

    avg_win = float(np.mean([t["pnl_r"] for t in wins])) if wins else 0.0
    avg_loss = float(np.mean([t["pnl_r"] for t in losses])) if losses else 0.0
    avg_mfe = float(np.mean([t["mfe_r"] for t in trades]))
    avg_mae = float(np.mean([t["mae_r"] for t in trades]))
    avg_bars = float(np.mean([t["bars_held"] for t in trades]))

    expired_count = sum(1 for t in trades if t.get("outcome") == "EXPIRED")
    expiration_rate = expired_count / n * 100.0

    return {
        "name": name,
        "trade_count": n,
        "win_count": len(wins),
        "loss_count": len(losses),
        "win_rate_pct": round(win_rate, 2),
        "net_pnl_r": round(total_pnl, 4),
        "net_expectancy_r": round(expectancy, 4),
        "profit_factor": round(profit_factor, 2),
        "max_drawdown_r": round(max_dd, 2),
        "avg_win_r": round(avg_win, 3),
        "avg_loss_r": round(avg_loss, 3),
        "avg_mfe_r": round(avg_mfe, 3),
        "avg_mae_r": round(avg_mae, 3),
        "avg_bars_held": round(avg_bars, 1),
        "expiration_rate_pct": round(expiration_rate, 2),
    }


def run_block_bootstrap(pnls: list[float], n_iter: int = 10000, block_size: int = 5) -> dict[str, Any]:
    """Execute stationary block bootstrap on trade P&L series."""
    if len(pnls) < 5:
        return {
            "expectancy_mean": 0.0,
            "expectancy_95_ci": [0.0, 0.0],
            "p_non_positive": 1.0,
        }

    arr = np.array(pnls)
    n = len(arr)
    boot_means = []

    rng = np.random.default_rng(seed=42)
    n_blocks = int(np.ceil(n / block_size))

    for _ in range(n_iter):
        start_indices = rng.integers(0, max(1, n - block_size + 1), size=n_blocks)
        sample = []
        for idx in start_indices:
            sample.extend(arr[idx : idx + block_size])
        sample = sample[:n]
        boot_means.append(float(np.mean(sample)))

    boot_means = np.array(boot_means)
    ci_low = float(np.percentile(boot_means, 2.5))
    ci_high = float(np.percentile(boot_means, 97.5))
    p_non_pos = float(np.mean(boot_means <= 0.0))

    return {
        "expectancy_mean": round(float(np.mean(boot_means)), 4),
        "expectancy_95_ci": [round(ci_low, 4), round(ci_high, 4)],
        "p_non_positive": round(p_non_pos, 4),
    }


def compute_fold_performance(trades: list[dict[str, Any]]) -> dict[str, Any]:
    """Evaluate performance across 3 chronological walk-forward folds."""
    f1_end = "2026-08-14"
    f2_end = "2026-08-31"

    fold1 = [t for t in trades if t["session_date"] <= f1_end]
    fold2 = [t for t in trades if f1_end < t["session_date"] <= f2_end]
    fold3 = [t for t in trades if t["session_date"] > f2_end]

    return {
        "fold_1_aug03_aug14": compute_metrics(fold1, "Fold 1"),
        "fold_2_aug17_aug31": compute_metrics(fold2, "Fold 2"),
        "fold_3_sep01_sep15": compute_metrics(fold3, "Fold 3"),
    }


def execute_challenger_pipeline() -> dict[str, Any]:
    """Execute complete Phase 3 & 4 research pipeline."""
    c5_spec = verify_c5_benchmark()
    c5_orders = load_c5_orders()
    logger.info("Loaded %d C5 baseline orders.", len(c5_orders))

    ohlcv_df = pd.read_parquet(DATASET_PATH)
    nifty_df = pd.read_parquet(NIFTY_PATH)

    dataset_sha256 = hashlib.sha256(DATASET_PATH.read_bytes()).hexdigest()
    nifty_sha256 = hashlib.sha256(NIFTY_PATH.read_bytes()).hexdigest()

    # Pre-index daily OHLCV for obstacle zone detection
    detector = SupportResistanceDetector()
    daily_bars_by_sym = {}
    for sym in ["HDFCBANK", "BHARTIARTL"]:
        s_df = ohlcv_df[ohlcv_df["symbol"] == sym].sort_values("timestamp").reset_index(drop=True)
        d_df = s_df.set_index("timestamp").resample("1D").agg({
            "open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"
        }).dropna().reset_index()
        daily_bars_by_sym[sym] = d_df

    regime_classifier = PointInTimeRegimeClassifier()

    # Enrich every C5 order with Point-in-Time features
    enriched_orders = []
    regime_audit_records = []

    for o in c5_orders:
        sym = o["symbol"]
        ts = pd.to_datetime(o["timestamp"])
        sess_date = o["session_date"]
        ist_time_str = o["ist_time"]

        # 1. Point-in-time regime classification
        pit_regime_res = regime_classifier.classify(nifty_df, decision_timestamp=ts)
        pit_regime = pit_regime_res.regime.value

        regime_audit_records.append({
            "order_id": o["order_id"],
            "session_date": sess_date,
            "ist_time": ist_time_str,
            "symbol": sym,
            "direction": o["direction"],
            "eod_reported_regime": o["regime"],
            "pit_regime": pit_regime,
            "pit_confidence": pit_regime_res.confidence,
            "pit_features": dict(pit_regime_res.features),
            "pit_reason_codes": list(pit_regime_res.reason_codes),
        })

        # 2. Timing classification: 13:00 IST boundary
        h, m = map(int, ist_time_str.split(":"))
        is_morning_or_midday = (h < 13)

        # 3. Obstacle clearance calculation (known at entry)
        sym_full = ohlcv_df[ohlcv_df["symbol"] == sym].sort_values("timestamp").reset_index(drop=True)
        intraday_up_to_ts = sym_full[
            (sym_full["timestamp"].dt.date.astype(str) == sess_date) & (sym_full["timestamp"] <= ts)
        ]
        df_15m = intraday_up_to_ts.set_index("timestamp").resample("15min").agg({
            "open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"
        }).dropna().reset_index()

        candles_5m = [
            {"timestamp": r["timestamp"].isoformat(), "open": float(r["open"]), "high": float(r["high"]), "low": float(r["low"]), "close": float(r["close"]), "volume": float(r["volume"])}
            for _, r in intraday_up_to_ts.iloc[-20:].iterrows()
        ]
        candles_15m = [
            {"timestamp": r["timestamp"].isoformat(), "open": float(r["open"]), "high": float(r["high"]), "low": float(r["low"]), "close": float(r["close"]), "volume": float(r["volume"])}
            for _, r in df_15m.iterrows()
        ]

        d_df = daily_bars_by_sym[sym]
        prior_daily = d_df[d_df["timestamp"].dt.date.astype(str) < sess_date]
        candles_daily = [
            {"timestamp": r["timestamp"].isoformat(), "open": float(r["open"]), "high": float(r["high"]), "low": float(r["low"]), "close": float(r["close"]), "volume": float(r["volume"])}
            for _, r in prior_daily.iloc[-10:].iterrows()
        ]

        zones = detector.detect_all_zones(
            symbol=sym,
            current_price=o["entry_price"],
            candles_5m=candles_5m,
            candles_15m=candles_15m,
            candles_daily=candles_daily,
        )

        curr_p = float(o["entry_price"])
        risk = float(o["risk_pts"])
        direction = o["direction"]

        opposing_dist = None
        nearest_zone_type = None
        if direction == "LONG":
            res_zones = [z for z in zones if z.lower_boundary > curr_p]
            if res_zones:
                nearest_res = min(res_zones, key=lambda z: z.lower_boundary - curr_p)
                opposing_dist = nearest_res.lower_boundary - curr_p
                nearest_zone_type = nearest_res.zone_type.value
        else:
            sup_zones = [z for z in zones if z.upper_boundary < curr_p]
            if sup_zones:
                nearest_sup = min(sup_zones, key=lambda z: curr_p - z.upper_boundary)
                opposing_dist = curr_p - nearest_sup.upper_boundary
                nearest_zone_type = nearest_sup.zone_type.value

        obstacle_rr = (opposing_dist / risk) if opposing_dist is not None else 999.0
        has_2r_clearance = (obstacle_rr >= 2.0)

        # Enriched trade payload
        enriched = dict(o)
        enriched["pit_regime"] = pit_regime
        enriched["pit_confidence"] = pit_regime_res.confidence
        enriched["is_before_1300_ist"] = is_morning_or_midday
        enriched["opposing_obstacle_dist_pts"] = round(opposing_dist, 2) if opposing_dist is not None else None
        enriched["nearest_obstacle_type"] = nearest_zone_type
        enriched["obstacle_rr_ratio"] = round(obstacle_rr, 2)
        enriched["has_2r_clearance"] = has_2r_clearance

        enriched_orders.append(enriched)

    # -------------------------------------------------------------
    # Define and Evaluate Candidates
    # -------------------------------------------------------------
    # C5: Baseline (All 62 orders)
    c5_trades = enriched_orders

    # C6: Regime Eligibility (Block PIT BEAR_TREND)
    c6_trades = [o for o in enriched_orders if o["pit_regime"] != "BEAR_TREND"]
    c6_rejected = [
        {
            "order_id": o["order_id"],
            "decision_id": o["decision_id"],
            "symbol": o["symbol"],
            "direction": o["direction"],
            "timestamp": o["timestamp"],
            "ist_time": o["ist_time"],
            "rejection_reason": "REJECTED_PIT_BEAR_TREND",
            "rejection_details": f"NIFTY 50 PIT Regime was {o['pit_regime']}",
            "counterfactual_is_win": o["is_win"],
            "counterfactual_pnl_r": o["pnl_r"],
            "counterfactual_pnl_inr": o["pnl_inr"],
            "counterfactual_outcome": o["outcome"],
        }
        for o in enriched_orders
        if o["pit_regime"] == "BEAR_TREND"
    ]

    # C7: Obstacle Clearance (Require obstacle_rr >= 2.0)
    c7_trades = [o for o in enriched_orders if o["has_2r_clearance"]]
    c7_rejected = [
        {
            "order_id": o["order_id"],
            "decision_id": o["decision_id"],
            "symbol": o["symbol"],
            "direction": o["direction"],
            "timestamp": o["timestamp"],
            "ist_time": o["ist_time"],
            "rejection_reason": "REJECTED_OBSTACLE_CLEARANCE_LT_2R",
            "rejection_details": f"Obstacle Clearance was {o['obstacle_rr_ratio']:.2f}R (< 2.0R required)",
            "counterfactual_is_win": o["is_win"],
            "counterfactual_pnl_r": o["pnl_r"],
            "counterfactual_pnl_inr": o["pnl_inr"],
            "counterfactual_outcome": o["outcome"],
        }
        for o in enriched_orders
        if not o["has_2r_clearance"]
    ]

    # C8: Afternoon Restriction (Require entry before 13:00 IST)
    c8_trades = [o for o in enriched_orders if o["is_before_1300_ist"]]
    c8_rejected = [
        {
            "order_id": o["order_id"],
            "decision_id": o["decision_id"],
            "symbol": o["symbol"],
            "direction": o["direction"],
            "timestamp": o["timestamp"],
            "ist_time": o["ist_time"],
            "rejection_reason": "REJECTED_AFTERNOON_SESSION_GE_1300_IST",
            "rejection_details": f"Entry time {o['ist_time']} IST was at or after 13:00 IST cutoff",
            "counterfactual_is_win": o["is_win"],
            "counterfactual_pnl_r": o["pnl_r"],
            "counterfactual_pnl_inr": o["pnl_inr"],
            "counterfactual_outcome": o["outcome"],
        }
        for o in enriched_orders
        if not o["is_before_1300_ist"]
    ]

    # C9: Combined Challenger (C6 + C7 + C8)
    c9_trades = []
    c9_rejected = []
    for o in enriched_orders:
        reasons = []
        if o["pit_regime"] == "BEAR_TREND":
            reasons.append("REJECTED_PIT_BEAR_TREND")
        if not o["has_2r_clearance"]:
            reasons.append("REJECTED_OBSTACLE_CLEARANCE_LT_2R")
        if not o["is_before_1300_ist"]:
            reasons.append("REJECTED_AFTERNOON_SESSION_GE_1300_IST")

        if not reasons:
            c9_trades.append(o)
        else:
            c9_rejected.append({
                "order_id": o["order_id"],
                "decision_id": o["decision_id"],
                "symbol": o["symbol"],
                "direction": o["direction"],
                "timestamp": o["timestamp"],
                "ist_time": o["ist_time"],
                "rejection_reasons": reasons,
                "rejection_details": f"Failed {len(reasons)} filter(s): {', '.join(reasons)}",
                "counterfactual_is_win": o["is_win"],
                "counterfactual_pnl_r": o["pnl_r"],
                "counterfactual_pnl_inr": o["pnl_inr"],
                "counterfactual_outcome": o["outcome"],
            })

    # -------------------------------------------------------------
    # Compute candidate statistics
    # -------------------------------------------------------------
    candidates = {
        "C5": {"trades": c5_trades, "rejected": [], "name": "Candidate C5 Frozen (Benchmark)"},
        "C6": {"trades": c6_trades, "rejected": c6_rejected, "name": "Challenger C6 (Regime Eligibility)"},
        "C7": {"trades": c7_trades, "rejected": c7_rejected, "name": "Challenger C7 (Obstacle Clearance)"},
        "C8": {"trades": c8_trades, "rejected": c8_rejected, "name": "Challenger C8 (Afternoon Restriction)"},
        "C9": {"trades": c9_trades, "rejected": c9_rejected, "name": "Challenger C9 (Combined Filter)"},
    }

    results = {}
    for cid, cdata in candidates.items():
        m = compute_metrics(cdata["trades"], cdata["name"])
        pnls = [t["pnl_r"] for t in cdata["trades"]]
        boot = run_block_bootstrap(pnls)
        folds = compute_fold_performance(cdata["trades"])

        # Counterfactual analysis on rejected trades
        rej_pnls = [r["counterfactual_pnl_r"] for r in cdata["rejected"]]
        rej_m = {
            "rejected_count": len(cdata["rejected"]),
            "counterfactual_wins": sum(1 for r in cdata["rejected"] if r["counterfactual_is_win"]),
            "counterfactual_losses": sum(1 for r in cdata["rejected"] if not r["counterfactual_is_win"]),
            "counterfactual_pnl_r": round(sum(rej_pnls), 4) if rej_pnls else 0.0,
            "counterfactual_expectancy_r": round(float(np.mean(rej_pnls)), 4) if rej_pnls else 0.0,
        }

        # Breakdown by symbol
        sym_perf = {}
        for s in ["HDFCBANK", "BHARTIARTL"]:
            s_trades = [t for t in cdata["trades"] if t["symbol"] == s]
            sym_perf[s] = compute_metrics(s_trades, s)

        # Breakdown by PIT regime
        reg_perf = {}
        for r_label in ["BULL_TREND", "COMPRESSED_RANGE", "BEAR_TREND", "VOLATILE_CHOP"]:
            r_trades = [t for t in cdata["trades"] if t.get("pit_regime") == r_label]
            if r_trades:
                reg_perf[r_label] = compute_metrics(r_trades, r_label)

        results[cid] = {
            "summary": m,
            "bootstrap": boot,
            "walk_forward_folds": folds,
            "counterfactual_rejections": rej_m,
            "symbol_breakdown": sym_perf,
            "regime_breakdown": reg_perf,
        }

    # -------------------------------------------------------------
    # Multiple Testing Correction (Holm-Bonferroni across C6-C9 vs C5)
    # -------------------------------------------------------------
    # Test Null: Challenger expectancy <= C5 expectancy (+0.0659R)
    c5_exp = results["C5"]["summary"]["net_expectancy_r"]
    hypotheses = []
    for cid in ["C6", "C7", "C8", "C9"]:
        ch_pnls = [t["pnl_r"] for t in candidates[cid]["trades"]]
        # Bootstrapped difference of means vs C5
        c5_pnls = [t["pnl_r"] for t in c5_trades]
        diffs = []
        rng = np.random.default_rng(seed=123)
        for _ in range(5000):
            sample_ch = rng.choice(ch_pnls, size=len(ch_pnls), replace=True)
            sample_c5 = rng.choice(c5_pnls, size=len(c5_pnls), replace=True)
            diffs.append(np.mean(sample_ch) - np.mean(sample_c5))
        diffs = np.array(diffs)
        p_val = float(np.mean(diffs <= 0.0))
        hypotheses.append({
            "candidate_id": cid,
            "name": candidates[cid]["name"],
            "observed_delta_r": round(results[cid]["summary"]["net_expectancy_r"] - c5_exp, 4),
            "p_value_raw": round(p_val, 4),
        })

    # Sort hypotheses by raw p-value ascending
    hypotheses.sort(key=lambda h: h["p_value_raw"])
    m_tests = len(hypotheses)
    for rank, h in enumerate(hypotheses, start=1):
        bonf_alpha = 0.05 / m_tests
        holm_alpha = 0.05 / (m_tests - rank + 1)
        h["bonferroni_threshold"] = round(bonf_alpha, 4)
        h["holm_bonferroni_threshold"] = round(holm_alpha, 4)
        h["significant_after_correction"] = (h["p_value_raw"] <= holm_alpha)

    # -------------------------------------------------------------
    # Write Isolated Artifacts for C6, C7, C8, C9
    # -------------------------------------------------------------
    specs_meta = {
        "C6": {
            "experiment_id": "EXP-C6-REGIME-ELIGIBILITY-V1",
            "parent_benchmark": "STRAT-C5-COMPOSITE-CHAMPION-V3",
            "parent_spec_sha256": EXPECTED_C5_SPEC_SHA256,
            "strategy_name": "Candidate C6: Point-in-Time Regime-Gated Dual Leaders",
            "filter_type": "REGIME_ELIGIBILITY",
            "filter_rule": "Reject entries if Point-in-Time NIFTY 50 is BEAR_TREND (session_return <= -0.25%)",
            "c5_baseline_parameters_preserved": True,
        },
        "C7": {
            "experiment_id": "EXP-C7-OBSTACLE-CLEARANCE-V1",
            "parent_benchmark": "STRAT-C5-COMPOSITE-CHAMPION-V3",
            "parent_spec_sha256": EXPECTED_C5_SPEC_SHA256,
            "strategy_name": "Candidate C7: Structural Obstacle Clearance Gated Dual Leaders",
            "filter_type": "OBSTACLE_CLEARANCE",
            "filter_rule": "Reject entries if distance to nearest opposing zone / swing pivot < 2.0R",
            "c5_baseline_parameters_preserved": True,
        },
        "C8": {
            "experiment_id": "EXP-C8-AFTERNOON-RESTRICTION-V1",
            "parent_benchmark": "STRAT-C5-COMPOSITE-CHAMPION-V3",
            "parent_spec_sha256": EXPECTED_C5_SPEC_SHA256,
            "strategy_name": "Candidate C8: Morning & Midday Only Dual Leaders (10:00-13:00 IST)",
            "filter_type": "SESSION_TIMING_RESTRICTION",
            "filter_rule": "Reject new entries at or after 13:00:00 IST strictly",
            "c5_baseline_parameters_preserved": True,
        },
        "C9": {
            "experiment_id": "EXP-C9-COMBINED-CHALLENGER-V1",
            "parent_benchmark": "STRAT-C5-COMPOSITE-CHAMPION-V3",
            "parent_spec_sha256": EXPECTED_C5_SPEC_SHA256,
            "strategy_name": "Candidate C9: Combined Regime, Obstacle & Timing Filtered Dual Leaders",
            "filter_type": "COMPOSITE_FILTER",
            "filter_rule": "Apply C6 (No BEAR_TREND) + C7 (Clearance >= 2.0R) + C8 (Entry before 13:00 IST)",
            "c5_baseline_parameters_preserved": True,
        },
    }

    for cid in ["C6", "C7", "C8", "C9"]:
        exp_dir = EXPERIMENTS_BASE_DIR / cid
        exp_dir.mkdir(parents=True, exist_ok=True)

        meta = specs_meta[cid]
        spec_bytes = json.dumps(meta, sort_keys=True).encode("utf-8")
        meta["config_fingerprint"] = hashlib.sha256(spec_bytes).hexdigest()
        meta["dataset_sha256"] = dataset_sha256
        meta["nifty_sha256"] = nifty_sha256
        meta["generated_at"] = datetime.now(timezone.utc).isoformat()
        meta["live_broker_locked"] = True

        with open(exp_dir / "candidate_spec.json", "w") as f:
            json.dump(meta, f, indent=2)

        with open(exp_dir / "trades_ledger.json", "w") as f:
            json.dump({
                "experiment_id": meta["experiment_id"],
                "candidate_id": cid,
                "config_fingerprint": meta["config_fingerprint"],
                "trade_count": len(candidates[cid]["trades"]),
                "orders": candidates[cid]["trades"],
            }, f, indent=2)

        with open(exp_dir / "rejected_signals_ledger.json", "w") as f:
            json.dump({
                "experiment_id": meta["experiment_id"],
                "candidate_id": cid,
                "config_fingerprint": meta["config_fingerprint"],
                "rejected_count": len(candidates[cid]["rejected"]),
                "rejected_signals": candidates[cid]["rejected"],
            }, f, indent=2)

        with open(exp_dir / "evaluation_summary.json", "w") as f:
            json.dump({
                "metadata": meta,
                "results": results[cid],
            }, f, indent=2)

        logger.info("Saved isolated experiment %s to %s", cid, exp_dir)

    # -------------------------------------------------------------
    # Save Master Audit and Results Artifacts
    # -------------------------------------------------------------
    # 1. Regime Audit
    audit_data = {
        "metadata": {
            "title": "Point-in-Time NIFTY 50 Regime Classification Audit",
            "classifier_version": regime_classifier.config.version,
            "classifier_config_fingerprint": regime_classifier.config.config_fingerprint,
            "dataset_sha256": dataset_sha256,
            "nifty_sha256": nifty_sha256,
            "total_orders_audited": len(regime_audit_records),
            "generated_at": datetime.now(timezone.utc).isoformat(),
        },
        "audit_records": regime_audit_records,
    }
    with open("docs/C5_REGIME_CLASSIFICATION_AUDIT.json", "w") as f:
        json.dump(audit_data, f, indent=2)

    # 2. Master Results
    master_results = {
        "metadata": {
            "title": "C5 Improvement Programme: Challenger Experiments C6-C9 Results",
            "dataset_sha256": dataset_sha256,
            "nifty_sha256": nifty_sha256,
            "c5_benchmark_spec_sha256": EXPECTED_C5_SPEC_SHA256,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "live_broker_locked": True,
        },
        "candidates": results,
        "multiple_testing_correction": {
            "baseline": "C5 Frozen Benchmark (+0.0659R)",
            "hypotheses_tested": hypotheses,
        },
    }
    with open("docs/C6_C9_CHALLENGER_RESULTS.json", "w") as f:
        json.dump(master_results, f, indent=2)

    logger.info("Completed challenger pipeline. Master results saved to docs/C6_C9_CHALLENGER_RESULTS.json")
    return master_results


if __name__ == "__main__":
    execute_challenger_pipeline()
