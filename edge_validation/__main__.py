"""CLI entrypoint: python -m edge_validation {run|status}."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import signal
import sys

import pandas as pd

from backtesting.engine import FillTimingMode

from .calendar_check import check_market_data_integrity, load_special_sessions_allowlist
from .gate import EdgeGate
from .models import GateRules
from .runner import run_phase2_validation, run_validation
from .store import EdgeValidationStore

DEFAULT_DATASET = "data/paper/strategy_ready_5m_20220101_20261208.parquet"
DEFAULT_OHLCV = "data/paper/ohlcv_5m_20220101_20261208.parquet"
DEFAULT_SPECIAL_SESSIONS = "config/special_sessions_allowlist.json"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="edge_validation")
    sub = parser.add_subparsers(dest="command", required=True)

    run_p = sub.add_parser("run", help="Run frozen-policy validation")
    run_p.add_argument("--strategy", required=True)
    run_p.add_argument("--policy", required=True)
    run_p.add_argument("--dataset", default=DEFAULT_DATASET)
    run_p.add_argument("--ohlcv", default=DEFAULT_OHLCV)
    run_p.add_argument("--store-dir", default=None)
    run_p.add_argument("--rules", default=None)
    run_p.add_argument("--timing", default="DELAY_N_BARS", choices=["NEXT_BAR_OPEN", "DELAY_N_BARS"])
    run_p.add_argument("--delay-bars", type=int, default=2)
    run_p.add_argument("--informational-delays", default="1,3", help="Comma-separated informational delay bars")
    run_p.add_argument("--folds", type=int, default=5)
    run_p.add_argument("--force", action="store_true")
    run_p.add_argument("--sizing-policy", default=None, choices=["advisory_clamped_v1"])
    run_p.add_argument("--advisory-cap", type=float, default=0.75)
    run_p.add_argument("--advisory-max-positions", type=int, default=1)
    run_p.add_argument("--special-sessions-config", default=DEFAULT_SPECIAL_SESSIONS)
    run_p.add_argument("--hypothesis-id", default=None, help="Pre-registered Phase 2 hypothesis_id (enforces Phase 2 strict mode)")
    run_p.add_argument("--hypothesis-store", default=None)
    run_p.add_argument("--trial-ledger", default=None)
    run_p.add_argument("--phase2", action="store_true", help="Force strict Phase 2 Navia + dual-mode + placebo + suite runner")
    run_p.add_argument("--timeout", type=int, default=0)

    stat_p = sub.add_parser("status", help="Query Edge Gate status")
    stat_p.add_argument("--strategy", default="BaselineStrategy_v1.0")
    stat_p.add_argument("--policy", default="structure_atr_v1.1")
    stat_p.add_argument("--store-dir", default=None)
    stat_p.add_argument("--rules", default=None)

    args = parser.parse_args(argv)
    store = EdgeValidationStore(args.store_dir) if args.store_dir else EdgeValidationStore()
    rules = GateRules.from_json(args.rules) if args.rules else GateRules.from_json()

    if args.command == "status":
        status = EdgeGate(store=store, rules=rules).status(args.strategy, args.policy)
        print(json.dumps(status.to_dict(), indent=2))
        return 0

    if args.timeout and args.timeout > 0 and hasattr(signal, "SIGALRM"):
        def _alarm(_signum: int, _frame: object) -> None:
            raise TimeoutError(f"edge_validation run exceeded timeout={args.timeout}s")
        signal.signal(signal.SIGALRM, _alarm)
        signal.alarm(args.timeout)

    df = pd.read_parquet(args.dataset)
    if args.ohlcv and Path(args.ohlcv).exists() and "volume" not in df.columns:
        ohlcv = pd.read_parquet(args.ohlcv, columns=["timestamp", "symbol", "open", "high", "low", "volume"])
        df = df.merge(ohlcv, on=["timestamp", "symbol"], how="left")

    allowlist = load_special_sessions_allowlist(args.special_sessions_config)
    cal_rep = check_market_data_integrity(
        df,
        special_sessions=allowlist,
    )

    info_results: list[dict[str, object]] = []
    if args.timing == "DELAY_N_BARS" and args.informational_delays:
        for raw_d in args.informational_delays.split(","):
            raw_d = raw_d.strip()
            if not raw_d:
                continue
            d_val = int(raw_d)
            if d_val == args.delay_bars:
                continue
            ir = run_validation(
                df,
                strategy_id=args.strategy,
                policy_version=args.policy,
                store=store,
                rules=rules,
                fill_timing_mode=FillTimingMode.DELAY_N_BARS,
                fill_delay_bars=d_val,
                folds=args.folds,
                force=args.force,
                sizing_policy=args.sizing_policy,
                advisory_position_cap_fraction=args.advisory_cap,
                advisory_max_concurrent_positions=args.advisory_max_positions,
            )
            info_results.append({
                "fill_delay_bars": d_val,
                "role": "INFORMATIONAL",
                "run_id": ir.run_id,
                "entries": ir.entries,
                "net_expectancy_per_entry": round(ir.net_expectancy_per_entry, 4),
                "net_pnl": round(ir.net_pnl, 2),
                "ci_lower": round(ir.ci_lower, 4),
                "null_status": ir.null_status,
                "null_p_value": ir.null_p_value,
            })

    if args.phase2 or args.hypothesis_id is not None:
        run, status = run_phase2_validation(
            df,
            hypothesis_id=args.hypothesis_id or "",
            hypothesis_store_path=args.hypothesis_store,
            store=store,
            rules=rules,
            trial_ledger_path=args.trial_ledger,
            strategy_id=args.strategy,
            policy_version=args.policy,
            fill_timing_mode=FillTimingMode(args.timing),
            fill_delay_bars=args.delay_bars,
            folds=args.folds,
            force=args.force,
            sizing_policy=args.sizing_policy,
            advisory_position_cap_fraction=args.advisory_cap,
            advisory_max_concurrent_positions=args.advisory_max_positions,
        )
        print(
            json.dumps(
                {
                    "phase2_strict": True,
                    "hypothesis_id": run.hypothesis_id,
                    "applied_special_sessions": list(cal_rep.applied_special_sessions),
                    "run": run.to_dict(),
                    "status": status.to_dict(),
                },
                indent=2,
            )
        )
        return 0

    run = run_validation(
        df,
        strategy_id=args.strategy,
        policy_version=args.policy,
        store=store,
        rules=rules,
        fill_timing_mode=FillTimingMode(args.timing),
        fill_delay_bars=args.delay_bars,
        folds=args.folds,
        force=args.force,
        sizing_policy=args.sizing_policy,
        advisory_position_cap_fraction=args.advisory_cap,
        advisory_max_concurrent_positions=args.advisory_max_positions,
    )
    status = EdgeGate(store=store, rules=rules).status(args.strategy, args.policy)
    print(
        json.dumps(
            {
                "gating_delay_bars": args.delay_bars,
                "applied_special_sessions": list(cal_rep.applied_special_sessions),
                "informational_runs": info_results,
                "run": run.to_dict(),
                "status": status.to_dict(),
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
