#!/usr/bin/env python3
"""Run Phase 3 Causal Feature IC Gate & Phase 4 Development Edge Gate Evaluation.

Guarantees:
- Operates strictly on Development data (<= dev_end dynamically loaded from
  experiments/holdout_split.json, i.e., 2026-07-17). NEVER evaluates or unlocks Holdout.
- Supports ``--dataset <path>`` (``--parquet`` alias) and ``--rules-profile {v1,v2}``
  while defaulting to the legacy pilot dataset and ``v1`` for full backward compatibility.
- Tracks exact input ``dataset_sha256`` in output summaries and ``trial_ledger.jsonl``.
- When ``--rules-profile v2`` is selected, evaluates all 4 Phase 4 playbooks plus a
  ``Coin Toss`` benchmark control (``is_benchmark_only=True``) against
  ``config/edge_gate_rules_v2.json`` with ``use_ml=False``.
- Preserves ``STOCK_BOT_LIVE_BROKER_ENABLED=false`` and ``PAPER_TRADING=True``.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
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
from backtesting.engine import FillTimingMode
from edge_validation.models import GateRules
from edge_validation.runner import build_coin_toss_benchmark_dataset, run_phase2_validation
from edge_validation.store import EdgeValidationStore
from research.hypothesis.store import HypothesisStore
from scripts.run_phase2_backtest_scheduler import load_dev_end_date
from trading.strategy.models import StrategyConfig
from validation.suite import TRIAL_LEDGER_PATH

DEFAULT_OHLCV_5M_PATH = REPO_ROOT / "data" / "paper" / "ohlcv_5m_20220101_20261208.parquet"
DEV_END_DATE_INCLUSIVE = "2026-07-17"


def compute_dataset_sha256(parquet_path: str | Path) -> str:
    """Compute SHA-256 hex digest over raw bytes of a Parquet dataset file."""
    digest = hashlib.sha256()
    with Path(parquet_path).open("rb") as fh:
        for block in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def load_development_5m_ohlcv(
    parquet_path: str | Path = DEFAULT_OHLCV_5M_PATH,
    *,
    dev_end_date: str | None = None,
    dev_start_date: str | None = None,
    holdout_split_path: str | Path | None = None,
) -> pd.DataFrame:
    """Load real NSE 5m OHLCV bars filtered strictly to Development boundary <= dev_end_date_cap."""
    cap = load_dev_end_date(holdout_split_path)
    effective_end = str(dev_end_date) if dev_end_date is not None else cap
    if effective_end > cap:
        raise PermissionError(
            f"Requested dev_end={effective_end} crosses sequestered boundary {cap}"
        )

    raw = pd.read_parquet(parquet_path)
    if raw.empty:
        return raw.copy()
    ts = pd.to_datetime(raw["timestamp"])
    if ts.dt.tz is None:
        ts = ts.dt.tz_localize("Asia/Kolkata")
    else:
        ts = ts.dt.tz_convert("Asia/Kolkata")
    raw = raw.copy()
    raw["timestamp"] = ts
    dates = ts.dt.strftime("%Y-%m-%d")
    # Hard-enforce dynamic dev_end_date_cap even if file contains post-cap rows
    mask = (dates <= cap) & (dates <= effective_end)
    if dev_start_date is not None:
        mask &= dates >= str(dev_start_date)
    dev = raw.loc[mask].copy().sort_values(["symbol", "timestamp"], kind="stable").reset_index(drop=True)
    if not dev.empty:
        max_bar_date = str(dev["timestamp"].dt.tz_convert("Asia/Kolkata").dt.strftime("%Y-%m-%d").max())
        assert max_bar_date <= cap, f"Holdout leakage blocked: max_bar_date={max_bar_date} > {cap}"
    return dev


def _build_pb_summary_row(
    *,
    playbook_id: str,
    hypothesis_id: str,
    raw_sigs: int,
    run: Any,
    status: Any,
    elapsed_sec: float,
) -> dict[str, Any]:
    return {
        "playbook_id": playbook_id,
        "hypothesis_id": hypothesis_id,
        "raw_signals": int(raw_sigs),
        "oos_trades": int(run.entries),
        "oos_days": int(run.days),
        "net_exp_bps": round(float(run.net_expectancy_bps or 0.0), 4),
        "ci_lower_bps": round(float(run.ci_lower_bps or 0.0), 4),
        "ci_upper_bps": round(float(run.ci_upper_bps or 0.0), 4),
        "expectancy_r": (round(float(run.expectancy_r), 4) if run.expectancy_r is not None else None),
        "realized_avg_win_r": (round(float(run.realized_avg_win_r), 4) if run.realized_avg_win_r is not None else None),
        "realized_avg_loss_r": (round(float(run.realized_avg_loss_r), 4) if run.realized_avg_loss_r is not None else None),
        "profit_factor": round(float(run.profit_factor or 0.0), 4),
        "max_drawdown_pct": (round(float(run.max_drawdown_pct), 4) if run.max_drawdown_pct is not None else None),
        "target_first_net_bps": round(float(run.target_first_net_expectancy_bps or 0.0), 4),
        "ambig_gap_bps": round(float(run.fill_mode_expectancy_gap_bps or 0.0), 4),
        "stress_2x_net_bps": (
            round(float(run.stress_2x_net_expectancy_bps), 4)
            if run.stress_2x_net_expectancy_bps is not None
            else None
        ),
        "param_perturbation_pass_fraction": run.param_perturbation_pass_fraction,
        "max_stock_profit_share": run.max_stock_profit_share,
        "max_year_profit_share": run.max_year_profit_share,
        "beats_null": bool(run.beats_null),
        "null_p_value": round(float(run.null_p_value or 1.0), 4),
        "beats_shifted_placebo": bool(run.beats_shifted_placebo),
        "shifted_placebo_bps": round(float(run.shifted_placebo_expectancy_bps or 0.0), 4),
        "beats_coin_toss": run.beats_coin_toss,
        "coin_toss_expectancy_bps": run.coin_toss_expectancy_bps,
        "is_benchmark_only": bool(run.is_benchmark_only),
        "wfe_pct": run.wfe_pct,
        "pbo": run.cpcv_pbo,
        "dsr": run.dsr,
        "decision": status.decision,
        "state": status.state.value,
        "reason": status.reason,
        "elapsed_sec": round(elapsed_sec, 2),
    }


def main(argv: list[str] | None = None) -> None:
    os.environ["STOCK_BOT_LIVE_BROKER_ENABLED"] = "false"
    os.environ["PAPER_TRADING"] = "True"

    dev_end_cap = load_dev_end_date()
    parser = argparse.ArgumentParser(description="Run Phase 3 IC Gate & Phase 4 Playbook Edge Gate on Dev slice")
    parser.add_argument("--dataset", dest="dataset", default=None, help="Path to 5m OHLCV Parquet dataset")
    parser.add_argument("--parquet", dest="parquet", default=str(DEFAULT_OHLCV_5M_PATH), help="Backward-compatible alias for --dataset")
    parser.add_argument("--rules-profile", choices=("v1", "v2"), default="v1")
    parser.add_argument("--dev-start", default="2022-01-01", help=f"Optional start date inside Dev <= {dev_end_cap}")
    parser.add_argument("--dev-end", default=dev_end_cap)
    parser.add_argument("--folds", type=int, default=5)
    parser.add_argument("--null-reps", type=int, default=500)
    parser.add_argument("--ic-perms", type=int, default=200)
    parser.add_argument("--capital-inr", type=float, default=20_000.0)
    parser.add_argument("--max-concurrent", type=int, default=1)
    parser.add_argument("--reuse-cache", action="store_true", help="Reuse cached Dev feature/playbook parquet & Phase 3 JSON if hash matches")
    parser.add_argument(
        "--out-summary",
        default=".stock_bot_runtime/backtest_health/phase4_dev_gate_summary.json",
    )
    args = parser.parse_args(argv)

    dataset_path = Path(args.dataset or args.parquet)
    if str(args.dev_end) > dev_end_cap:
        raise PermissionError(f"Requested dev_end={args.dev_end} crosses sequestered boundary {dev_end_cap}")
    if not dataset_path.is_file():
        raise FileNotFoundError(f"Dataset parquet not found: {dataset_path}")

    rules = GateRules.from_profile(args.rules_profile)
    if rules.use_ml:
        raise ValueError("Phase 5 ML must remain parked (use_ml=False) for Phase 3/4 Dev evaluation")

    t0 = time.monotonic()
    dataset_sha256 = compute_dataset_sha256(dataset_path)
    ds_tag = dataset_sha256[:12]

    cache_dir = REPO_ROOT / ".stock_bot_runtime" / "cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    pb_cache_path = cache_dir / f"phase4_dev_playbooks_{ds_tag}_{args.dev_start.replace('-', '')}_{args.dev_end.replace('-', '')}.parquet"
    ic_report_path = Path(DEFAULT_FEATURE_GATE_REPORT_PATH)
    ic_cache_path = cache_dir / f"phase3_ic_gate_{ds_tag}.json"

    if args.reuse_cache and pb_cache_path.is_file() and ic_cache_path.is_file():
        pb_base_df = pd.read_parquet(pb_cache_path)
        ic_payload = json.loads(ic_cache_path.read_text(encoding="utf-8"))
        print(
            f"Loaded cached Phase 4 Dev matrix ({len(pb_base_df)} rows, sha={ds_tag}) + Phase 3 IC Gate "
            f"(SURVIVED={len(ic_payload.get('surviving_features', []))}) in {time.monotonic() - t0:.1f}s",
            flush=True,
        )
        ic_dict_for_summary = ic_payload
    else:
        dev_raw = load_development_5m_ohlcv(dataset_path, dev_start_date=args.dev_start, dev_end_date=args.dev_end)
        sym_u = dev_raw["symbol"].astype(str).str.strip().str.upper()
        bench_df = dev_raw[sym_u == "NIFTY 50"].copy()
        eq_df = dev_raw[sym_u != "NIFTY 50"].copy()

        print(
            f"Loaded Dev 5m bars [{args.dev_start}..{args.dev_end}] (sha={ds_tag}): "
            f"equities={len(eq_df)} rows ({eq_df['symbol'].nunique()} syms), benchmark={len(bench_df)} rows",
            flush=True,
        )

        feat_cache_path = cache_dir / f"phase3_dev_features_{ds_tag}_{args.dev_start.replace('-', '')}_{args.dev_end.replace('-', '')}.parquet"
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
            report_path=ic_report_path,
            precomputed_features_df=feat_df,
        )
        ic_dict_for_summary = ic_rep.to_dict()
        ic_cache_path.write_text(json.dumps(ic_dict_for_summary, indent=2), encoding="utf-8")
        print(
            f"Phase 3 IC Gate ({ic_rep.assumed_round_trip_cost_bps:.2f} bps RT hurdle): "
            f"SURVIVED={len(ic_rep.surviving_features)} {list(ic_rep.surviving_features)} | "
            f"DROPPED={len(ic_rep.dropped_features)}",
            flush=True,
        )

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

    max_bar_date = (
        str(pd.to_datetime(pb_base_df["timestamp"]).dt.tz_convert("Asia/Kolkata").dt.strftime("%Y-%m-%d").max())
        if not pb_base_df.empty
        else ""
    )
    if max_bar_date and max_bar_date > dev_end_cap:
        raise PermissionError(f"Holdout leakage blocked: cached matrix max_bar_date={max_bar_date} > {dev_end_cap}")

    hstore = HypothesisStore()
    estore = EdgeValidationStore()
    playbook_summaries: list[dict[str, Any]] = []
    profile_tag = args.rules_profile.upper()
    policy_ver = f"phase4_{args.rules_profile}"
    exp_family = f"phase4_playbooks_{args.rules_profile}"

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

    universe_syms = tuple(sorted(pb_base_df["symbol"].astype(str).str.upper().unique().tolist()))
    pos_cap = min(0.75, 0.70 / max(1, int(args.max_concurrent)))

    for pb_id in PHASE4_PLAYBOOK_IDS:
        t_pb = time.monotonic()
        pb_cols = [c for c in pb_col_map[pb_id] if c in pb_base_df.columns]
        routed_df = pb_base_df[base_keep_cols + pb_cols]
        raw_sigs = int((routed_df[pb_col_map[pb_id][0]] != 0).sum())
        hypo_id = f"HYPO-PHASE4-{pb_id}-{profile_tag}"
        hstore.register_phase2_hypothesis(
            hypothesis_id=hypo_id,
            title=f"Phase 4 Playbook {pb_id} ({profile_tag}, Dev <= {args.dev_end}, Mar 2026 Navia + Conservative Slippage)",
            target_symbol=f"UNIVERSE_{len(universe_syms)}",
            universe=universe_syms,
            signal_spec={
                "strategy_id": pb_id,
                "policy_version": policy_ver,
                "playbook_id": pb_id,
                "fill_timing_mode": "NEXT_BAR_OPEN",
                "fill_delay_bars": 0,
                "partial_exit_fraction": 1.0,
                "max_holding_minutes": 360.0,
                "starting_equity": float(args.capital_inr),
                "use_ml": False,
                "is_benchmark_only": False,
            },
            cost_preset="navia_intraday_equity",
            slippage_tier="high",
            experiment_family=exp_family,
        )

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
            advisory_position_cap_fraction=pos_cap if args.max_concurrent > 1 else 0.75,
            advisory_max_concurrent_positions=int(args.max_concurrent),
            null_replications=args.null_reps,
            dataset_hash_override=dataset_sha256,
            allow_internal_gaps=True,
            force=True,
        )
        pb_row = _build_pb_summary_row(
            playbook_id=pb_id,
            hypothesis_id=hypo_id,
            raw_sigs=raw_sigs,
            run=run,
            status=status,
            elapsed_sec=time.monotonic() - t_pb,
        )
        playbook_summaries.append(pb_row)
        print(
            f"  [{pb_id}] ({args.rules_profile}) decision={pb_row['decision']} raw={raw_sigs} "
            f"oos_trades={pb_row['oos_trades']} net={pb_row['net_exp_bps']:+.2f} bps "
            f"R={pb_row['expectancy_r']} PF={pb_row['profit_factor']:.3f} "
            f"null_p={pb_row['null_p_value']:.4f} beats_shift={pb_row['beats_shifted_placebo']} "
            f"beats_coin={pb_row['beats_coin_toss']} ({pb_row['elapsed_sec']}s)",
            flush=True,
        )

    # Under v2, also run the explicit Coin Toss benchmark control (hard-blocked from promotion)
    coin_summary_row: dict[str, Any] | None = None
    if args.rules_profile == "v2":
        t_ct = time.monotonic()
        routed_all = route_phase4_playbooks(pb_base_df)
        pb_active = routed_all.loc[routed_all["playbook_dir"] != 0, ["symbol", "timestamp"]].copy()
        entry_proxy = pb_active.rename(columns={"timestamp": "entry_time"})
        coin_df = build_coin_toss_benchmark_dataset(
            routed_all[base_keep_cols + [c for c in ("playbook_dir", "playbook_stop_bps", "playbook_target_bps", "playbook_trail_atr_mult", "playbook_eod_minute", "playbook_name") if c in routed_all.columns]],
            entry_df=entry_proxy,
            fill_timing_mode=FillTimingMode.SAME_BAR_CLOSE,
            strategy_config=StrategyConfig(strategy_id="COIN_TOSS", playbook_id="PHASE4_ROUTED"),
            seed=rules.coin_toss_seed,
        )
        coin_hypo_id = "HYPO-PHASE4-COIN_TOSS-V2"
        hstore.register_phase2_hypothesis(
            hypothesis_id=coin_hypo_id,
            title=f"Phase 4 Coin Toss Benchmark Control (V2, Dev <= {args.dev_end})",
            target_symbol=f"UNIVERSE_{len(universe_syms)}",
            universe=universe_syms,
            signal_spec={
                "strategy_id": "COIN_TOSS",
                "policy_version": "coin_toss_v2",
                "playbook_id": "PHASE4_ROUTED",
                "fill_timing_mode": "NEXT_BAR_OPEN",
                "fill_delay_bars": 0,
                "partial_exit_fraction": 1.0,
                "max_holding_minutes": 360.0,
                "starting_equity": float(args.capital_inr),
                "use_ml": False,
                "is_benchmark_only": True,
            },
            cost_preset="navia_intraday_equity",
            slippage_tier="high",
            experiment_family=exp_family,
        )
        ct_run, ct_status = run_phase2_validation(
            coin_df,
            hypothesis_id=coin_hypo_id,
            hypothesis_store_path=hstore.path,
            store=estore,
            rules=rules,
            trial_ledger_path=TRIAL_LEDGER_PATH,
            folds=args.folds,
            train_ratio=0.50,
            starting_equity=float(args.capital_inr),
            advisory_position_cap_fraction=pos_cap if args.max_concurrent > 1 else 0.75,
            advisory_max_concurrent_positions=int(args.max_concurrent),
            null_replications=args.null_reps,
            dataset_hash_override=dataset_sha256,
            is_benchmark_only=True,
            allow_internal_gaps=True,
            force=True,
        )
        coin_summary_row = _build_pb_summary_row(
            playbook_id="COIN_TOSS",
            hypothesis_id=coin_hypo_id,
            raw_sigs=int((coin_df["playbook_dir"] != 0).sum()) if "playbook_dir" in coin_df.columns else 0,
            run=ct_run,
            status=ct_status,
            elapsed_sec=time.monotonic() - t_ct,
        )
        playbook_summaries.append(coin_summary_row)
        print(
            f"  [COIN_TOSS] (v2 benchmark) decision={coin_summary_row['decision']} "
            f"oos_trades={coin_summary_row['oos_trades']} net={coin_summary_row['net_exp_bps']:+.2f} bps "
            f"R={coin_summary_row['expectancy_r']} ({coin_summary_row['elapsed_sec']}s)",
            flush=True,
        )

    summary_payload = {
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "dataset_path": str(dataset_path),
        "dataset_sha256": dataset_sha256,
        "rules_profile": args.rules_profile,
        "rules_version": rules.rules_version,
        "use_ml": bool(rules.use_ml),
        "dev_end_date_cap": dev_end_cap,
        "max_bar_date": max_bar_date,
        "dev_window": {"start": args.dev_start, "end": args.dev_end},
        "capital_inr": args.capital_inr,
        "holdout_untouched": not (REPO_ROOT / "experiments" / "holdout_consumed.json").exists(),
        "phase3_ic_gate": ic_dict_for_summary,
        "phase4_playbooks": playbook_summaries,
        "coin_toss_benchmark": coin_summary_row,
        "total_elapsed_sec": round(time.monotonic() - t0, 2),
    }
    out_p = Path(args.out_summary)
    out_p.parent.mkdir(parents=True, exist_ok=True)
    out_p.write_text(json.dumps(summary_payload, indent=2), encoding="utf-8")
    print(f"Saved Phase 3/4 summary to {out_p} in {time.monotonic() - t0:.1f}s")


if __name__ == "__main__":
    main()
