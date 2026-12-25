#!/usr/bin/env python3
"""Run Phase 3 Causal Feature IC Gate & Phase 4 Development Edge Gate Evaluation.

Guarantees:
- Operates strictly on Development data (<= 2026-07-17). NEVER accesses or unlocks Holdout.
- Evaluates Phase 3 features for prefix-invariance leakage and shuffled-label Spearman IC,
  excluding kyle_lambda and Roll spread on 5m bars, and writes
  .stock_bot_runtime/features/phase3_feature_gate_report.json.
- Pre-registers each Phase 4 playbook (M1_ORB_WIDE, M1_VWAP_MR_RANGE, M1_GAP_AND_GO,
  M1_PDH_PDL_SWEEP) in HypothesisStore and evaluates all of them honestly through Phase 2
  EdgeGate (STOP_FIRST, TARGET_FIRST, shifted + null-permutation placebos, WFA, CPCV,
  PF > 1.3, verified March 1, 2026 Navia + conservative fallback slippage) with zero OOS tuning.
- Preserves STOCK_BOT_LIVE_BROKER_ENABLED=false and PAPER_TRADING=True.

Does not guarantee:
- Passing EdgeGate verdicts; rejected playbooks are recorded honestly as REJECTED.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import time
from typing import Any

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from alpha.feature_gate import (
    DEFAULT_FEATURE_GATE_REPORT_PATH,
    FeatureGateConfig,
    evaluate_phase3_feature_gate,
)
from alpha.features import PHASE3_CANDIDATE_FEATURES, build_phase3_causal_features
from alpha.playbooks import generate_phase4_playbooks
from alpha.router import PHASE4_PLAYBOOK_IDS, attach_causal_nifty_alignment, route_phase4_playbooks
from edge_validation.models import GateRules
from edge_validation.runner import run_phase2_validation
from edge_validation.store import EdgeValidationStore
from research.hypothesis.store import HypothesisStore
from validation.suite import TRIAL_LEDGER_PATH

DEFAULT_OHLCV_5M_PATH = REPO_ROOT / "data" / "paper" / "ohlcv_5m_20220101_20261208.parquet"
DEV_END_DATE_INCLUSIVE = "2026-07-17"


def load_development_5m_ohlcv(
    parquet_path: str | Path = DEFAULT_OHLCV_5M_PATH,
    *,
    dev_end_date: str = DEV_END_DATE_INCLUSIVE,
    dev_start_date: str | None = None,
) -> pd.DataFrame:
    """Load real NSE 5m OHLCV bars filtered strictly to Development boundary <= 2026-07-17."""
    raw = pd.read_parquet(parquet_path)
    ts = pd.to_datetime(raw["timestamp"])
    if ts.dt.tz is None:
        ts = ts.dt.tz_localize("Asia/Kolkata")
    else:
        ts = ts.dt.tz_convert("Asia/Kolkata")
    raw["timestamp"] = ts
    dates = ts.dt.strftime("%Y-%m-%d")
    mask = dates <= str(dev_end_date)
    if dev_start_date is not None:
        mask &= dates >= str(dev_start_date)
    dev = raw.loc[mask].copy().sort_values(["symbol", "timestamp"], kind="stable").reset_index(drop=True)
    return dev


def main() -> None:
    os.environ["STOCK_BOT_LIVE_BROKER_ENABLED"] = "false"

    parser = argparse.ArgumentParser(description="Run Phase 3 IC Gate & Phase 4 Playbook Edge Gate on Dev slice")
    parser.add_argument("--parquet", default=str(DEFAULT_OHLCV_5M_PATH))
    parser.add_argument("--dev-start", default="2022-01-01", help="Optional start date inside Dev <= 2026-07-17")
    parser.add_argument("--dev-end", default=DEV_END_DATE_INCLUSIVE)
    parser.add_argument("--folds", type=int, default=5)
    parser.add_argument("--null-reps", type=int, default=500)
    parser.add_argument("--ic-perms", type=int, default=200)
    parser.add_argument("--capital-inr", type=float, default=20_000.0)
    parser.add_argument("--reuse-cache", action="store_true", help="Reuse cached Dev feature/playbook parquet & Phase 3 JSON if already computed")
    parser.add_argument(
        "--out-summary",
        default=".stock_bot_runtime/backtest_health/phase4_dev_gate_summary.json",
    )
    args = parser.parse_args()

    if str(args.dev_end) > DEV_END_DATE_INCLUSIVE:
        raise PermissionError(f"Requested dev_end={args.dev_end} crosses sequestered boundary {DEV_END_DATE_INCLUSIVE}")

    t0 = time.monotonic()
    cache_dir = REPO_ROOT / ".stock_bot_runtime" / "cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    pb_cache_path = cache_dir / f"phase4_dev_playbooks_{args.dev_start.replace('-', '')}_{args.dev_end.replace('-', '')}.parquet"
    ic_report_path = Path(DEFAULT_FEATURE_GATE_REPORT_PATH)

    if args.reuse_cache and pb_cache_path.is_file() and ic_report_path.is_file():
        pb_base_df = pd.read_parquet(pb_cache_path)
        ic_payload = json.loads(ic_report_path.read_text(encoding="utf-8"))
        print(
            f"Loaded cached Phase 4 Dev matrix ({len(pb_base_df)} rows) + Phase 3 IC Gate "
            f"(SURVIVED={len(ic_payload.get('surviving_features', []))}) in {time.monotonic() - t0:.1f}s",
            flush=True,
        )
        ic_dict_for_summary = ic_payload
    else:
        dev_raw = load_development_5m_ohlcv(args.parquet, dev_start_date=args.dev_start, dev_end_date=args.dev_end)
        sym_u = dev_raw["symbol"].astype(str).str.strip().str.upper()
        bench_df = dev_raw[sym_u == "NIFTY 50"].copy()
        eq_df = dev_raw[sym_u != "NIFTY 50"].copy()

        print(
            f"Loaded Dev 5m bars [{args.dev_start}..{args.dev_end}]: equities={len(eq_df)} rows ({eq_df['symbol'].nunique()} syms), benchmark={len(bench_df)} rows",
            flush=True,
        )

        # Step 1: Build Phase 3 causal features on equities once (cache on Dev slice), run Phase 3 IC Drop Gate
        feat_cache_path = cache_dir / f"phase3_dev_features_{args.dev_start.replace('-', '')}_{args.dev_end.replace('-', '')}.parquet"
        t_f0 = time.monotonic()
        if feat_cache_path.is_file():
            cached_feat = pd.read_parquet(feat_cache_path)
            if len(cached_feat) == len(eq_df):
                feat_df = cached_feat
                print(f"Loaded cached Phase 3 causal features ({len(feat_df)} rows) in {time.monotonic() - t_f0:.1f}s", flush=True)
            else:
                feat_df = build_phase3_causal_features(eq_df, include_corporate_actions=True, attach_screener=True, attach_regime=True)
                feat_df.to_parquet(feat_cache_path, index=False)
                print(f"Built & cached Phase 3 causal features in {time.monotonic() - t_f0:.1f}s", flush=True)
        else:
            feat_df = build_phase3_causal_features(eq_df, include_corporate_actions=True, attach_screener=True, attach_regime=True)
            feat_df.to_parquet(feat_cache_path, index=False)
            print(f"Built & cached Phase 3 causal features in {time.monotonic() - t_f0:.1f}s", flush=True)

        ic_rep = evaluate_phase3_feature_gate(
            eq_df,
            feature_builder=build_phase3_causal_features,
            candidate_features=list(PHASE3_CANDIDATE_FEATURES) + ["kyle_lambda", "roll_spread"],
            config=FeatureGateConfig(
                horizon_bars=6,
                n_permutations=args.ic_perms,
                cost_profile="navia_intraday_equity",
                slippage_tier="high",
                notional_inr=args.capital_inr,
            ),
            report_path=DEFAULT_FEATURE_GATE_REPORT_PATH,
            precomputed_features_df=feat_df,
        )
        ic_dict_for_summary = ic_rep.to_dict()
        print(
            f"Phase 3 IC Gate ({ic_rep.assumed_round_trip_cost_bps:.2f} bps RT hurdle): "
            f"SURVIVED={len(ic_rep.surviving_features)} {list(ic_rep.surviving_features)} | "
            f"DROPPED={len(ic_rep.dropped_features)}",
            flush=True,
        )

        # Step 2: Precompute Phase 4 playbook signals ONCE over the causal Dev feature matrix
        feat_with_nifty = attach_causal_nifty_alignment(feat_df, benchmark_df=bench_df)
        pb_base_df = generate_phase4_playbooks(feat_with_nifty)
        if "regime" not in pb_base_df.columns:
            pb_base_df["regime"] = np.where(
                pd.to_numeric(pb_base_df.get("vwap_distance_pct", 0.0), errors="coerce").fillna(0.0) >= 0.0,
                "TREND_UP",
                "TREND_DOWN",
            )
        if "regime_probability" not in pb_base_df.columns:
            pb_base_df["regime_probability"] = 0.80

        pb_base_df.to_parquet(pb_cache_path, index=False)
        print(f"Cached Dev Phase 3+4 feature/playbook matrix to {pb_cache_path}", flush=True)

    hstore = HypothesisStore()
    estore = EdgeValidationStore()
    rules = GateRules.from_json()
    playbook_summaries: list[dict[str, Any]] = []

    pb_col_map = {
        "M1_ORB_WIDE": ("m1_orb_wide_dir", "m1_orb_wide_sl_bps", "m1_orb_wide_tp_bps"),
        "M1_VWAP_MR_RANGE": ("m1_vwap_mr_dir", "m1_vwap_mr_sl_bps", "m1_vwap_mr_tp_bps"),
        "M1_GAP_AND_GO": ("m1_gap_and_go_dir", "m1_gap_and_go_sl_bps", "m1_gap_and_go_tp_bps"),
        "M1_PDH_PDL_SWEEP": ("m1_pdh_pdl_sweep_dir", "m1_pdh_pdl_sweep_sl_bps", "m1_pdh_pdl_sweep_tp_bps"),
    }
    base_keep_cols = [
        c
        for c in (
            "timestamp",
            "symbol",
            "open",
            "high",
            "low",
            "close",
            "volume",
            "adj_open",
            "adj_high",
            "adj_low",
            "adj_close",
            "adj_volume",
            "is_corp_action_ex_date",
            "adjustment_factor",
            "regime",
            "regime_probability",
            "higher_high",
            "higher_low",
            "lower_low",
            "lower_high",
            "vwap_distance_pct",
            "rvol_20",
            "atr_14",
            "atr_14_causal",
        )
        if c in pb_base_df.columns
    ]

    for pb_id in PHASE4_PLAYBOOK_IDS:
        t_pb = time.monotonic()
        pb_cols = [c for c in pb_col_map[pb_id] if c in pb_base_df.columns]
        routed_df = pb_base_df[base_keep_cols + pb_cols]
        raw_sigs = int((routed_df[pb_col_map[pb_id][0]] != 0).sum())
        hypo_id = f"HYPO-PHASE4-{pb_id}-V1"
        hstore.register_phase2_hypothesis(
            hypothesis_id=hypo_id,
            title=f"Phase 4 Playbook {pb_id} (Dev <= {args.dev_end}, Mar 2026 Navia + Conservative Slippage)",
            target_symbol="PILOT_10",
            universe=tuple(sorted(routed_df["symbol"].unique().tolist())),
            signal_spec={
                "strategy_id": pb_id,
                "policy_version": "phase4_v1",
                "playbook_id": pb_id,
                "fill_timing_mode": "NEXT_BAR_OPEN",
                "fill_delay_bars": 0,
                "partial_exit_fraction": 1.0,
                "max_holding_minutes": 360.0,
                "starting_equity": float(args.capital_inr),
            },
            cost_preset="navia_intraday_equity",
            slippage_tier="high",
            experiment_family="phase4_playbooks_v1",
        )

        # Ensure calendar continuity checks tolerate NSE historical gaps on multi-year 5m extracts
        run, status = run_phase2_validation(
            routed_df,
            hypothesis_id=hypo_id,
            hypothesis_store_path=hstore.path,
            store=estore,
            rules=rules,
            trial_ledger_path=TRIAL_LEDGER_PATH,
            folds=args.folds,
            train_ratio=0.50,
            starting_equity=float(args.capital_inr),
            null_replications=args.null_reps,
            allow_internal_gaps=True,
            force=True,
        )
        pb_row = {
            "playbook_id": pb_id,
            "hypothesis_id": hypo_id,
            "raw_signals": raw_sigs,
            "oos_trades": int(run.entries),
            "oos_days": int(run.days),
            "net_exp_bps": round(float(run.net_expectancy_bps or 0.0), 4),
            "ci_lower_bps": round(float(run.ci_lower_bps or 0.0), 4),
            "ci_upper_bps": round(float(run.ci_upper_bps or 0.0), 4),
            "profit_factor": round(float(run.profit_factor or 0.0), 4),
            "target_first_net_bps": round(float(run.target_first_net_expectancy_bps or 0.0), 4),
            "ambig_gap_bps": round(float(run.fill_mode_expectancy_gap_bps or 0.0), 4),
            "beats_null": bool(run.beats_null),
            "null_p_value": round(float(run.null_p_value or 1.0), 4),
            "beats_shifted_placebo": bool(run.beats_shifted_placebo),
            "shifted_placebo_bps": round(float(run.shifted_placebo_expectancy_bps or 0.0), 4),
            "wfe_pct": run.wfe_pct,
            "pbo": run.cpcv_pbo,
            "dsr": run.dsr,
            "decision": status.decision,
            "state": status.state.value,
            "reason": status.reason,
            "elapsed_sec": round(time.monotonic() - t_pb, 2),
        }
        playbook_summaries.append(pb_row)
        print(
            f"  [{pb_id}] decision={pb_row['decision']} raw={raw_sigs} oos_trades={pb_row['oos_trades']} "
            f"net={pb_row['net_exp_bps']:+.2f} bps CI=[{pb_row['ci_lower_bps']:+.2f},{pb_row['ci_upper_bps']:+.2f}] "
            f"PF={pb_row['profit_factor']:.3f} null_p={pb_row['null_p_value']:.4f} "
            f"beats_shift={pb_row['beats_shifted_placebo']} ({pb_row['elapsed_sec']}s)",
            flush=True,
        )

    summary_payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "dev_window": {"start": args.dev_start, "end": args.dev_end},
        "capital_inr": args.capital_inr,
        "holdout_untouched": not (REPO_ROOT / "experiments" / "holdout_consumed.json").exists(),
        "phase3_ic_gate": ic_dict_for_summary,
        "phase4_playbooks": playbook_summaries,
        "total_elapsed_sec": round(time.monotonic() - t0, 2),
    }
    out_p = Path(args.out_summary)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(json.dumps(summary_payload, indent=2), encoding="utf-8")
    print(f"Saved Phase 3/4 summary to {out_p} in {time.monotonic() - t0:.1f}s")


if __name__ == "__main__":
    main()
