"""Research-only experimental shadow publisher wrapper (SB-PAPER-01.3.7.4.7).

Supports generating non-canonical shadow session snapshots with an extended
30-minute setup-validity horizon to evaluate causal limit touches under
discrete 5-minute candle replay without altering production engine contracts.

Guarantees & Safeguards:
- Strictly non-canonical: Injects explicit `is_canonical=False` metadata and disclaimer.
- Strict namespace isolation: Enforces storage exclusively under `.stock_bot_runtime/experiments/`.
- Fails closed if directed at canonical runtime session paths.
- Preserves broker isolation: broker_execution is strictly False.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import time
from typing import Any, Mapping

from scripts.publish_live_review_snapshot import (
    ShadowCycleStore,
    format_display_price,
    format_display_ratio,
    get_market_feed,
    is_live_market_hours,
    publish_snapshot,
)


EXPERIMENT_ID: str = "EXP-SHADOW-30M-VALIDITY-V1"
EXPERIMENT_VERSION: str = "1.11.4-exp-validity30m"
DEFAULT_EXPERIMENTAL_VALIDITY_MINUTES: float = 30.0
DEFAULT_EXPERIMENTAL_DIR: Path = Path(".stock_bot_runtime/experiments/shadow_30m")


def get_experimental_metadata(validity_minutes: float = DEFAULT_EXPERIMENTAL_VALIDITY_MINUTES) -> dict[str, Any]:
    """Return immutable non-canonical experimental provenance metadata."""
    return {
        "is_canonical": False,
        "experiment_id": EXPERIMENT_ID,
        "experiment_version": EXPERIMENT_VERSION,
        "validity_horizon_minutes": float(validity_minutes),
        "validity_horizon_seconds": float(validity_minutes) * 60.0,
        "disclaimer": (
            "NON-CANONICAL RESEARCH EXPERIMENT: Setup validity extended to evaluate "
            "multi-bar limit-touch fills under discrete 5-minute bar replay."
        ),
    }


def validate_experimental_output_dir(output_path: Path | str) -> Path:
    """Ensure experimental artifacts are written exclusively to experimental namespaces.

    Raises:
        ValueError: If target path resides inside canonical production or session directories.
    """
    resolved = Path(output_path).resolve()
    resolved_str = str(resolved)

    # Hard guard: forbid pointing to canonical session archives or baseline directories
    canonical_markers = [
        "/.stock_bot_runtime/sessions/",
        "/.stock_bot_runtime/decisions/",
        "/.stock_bot_runtime/paper_soak_",
    ]
    for marker in canonical_markers:
        if marker in resolved_str:
            raise ValueError(
                f"Safety Violation: Experimental publisher cannot target canonical directory '{resolved}'. "
                f"Experimental artifacts must be strictly isolated under '.stock_bot_runtime/experiments/'."
            )

    # Must contain 'experiments' in path hierarchy
    if "experiments" not in resolved.parts:
        raise ValueError(
            f"Safety Violation: Target path '{resolved}' must reside under an 'experiments' hierarchy "
            f"(e.g. '.stock_bot_runtime/experiments/...')."
        )

    return resolved


def publish_experimental_snapshot(
    output_path: Path | str = DEFAULT_EXPERIMENTAL_DIR / "operator_snapshot.json",
    *,
    cycles_store: ShadowCycleStore | None = None,
    validity_minutes: float = DEFAULT_EXPERIMENTAL_VALIDITY_MINUTES,
    now_dt: datetime | None = None,
    cadence_seconds: float = 1.0,
    market_feed: Any = None,
    setup_store: Any = None,
) -> dict[str, Any]:
    """Generate a single experimental snapshot with non-canonical setup validity."""
    resolved_output = validate_experimental_output_dir(output_path)
    resolved_output.parent.mkdir(parents=True, exist_ok=True)

    exp_meta = get_experimental_metadata(validity_minutes=validity_minutes)

    target_cycles_store = cycles_store
    if target_cycles_store is None:
        cycles_path = resolved_output.parent / "cycles.jsonl"
        validate_experimental_output_dir(cycles_path)
        target_cycles_store = ShadowCycleStore(cycles_path)

    # Publish through standard publisher using explicit experimental overrides
    return publish_snapshot(
        output_path=resolved_output,
        market_feed=market_feed,
        now_dt=now_dt,
        setup_store=setup_store,
        cycles_store=target_cycles_store,
        cadence_seconds=cadence_seconds,
        validity_minutes=validity_minutes,
        experimental_metadata=exp_meta,
    )


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for experimental shadow publisher."""
    parser = argparse.ArgumentParser(
        description="STOCK_BOT V1 — Experimental 30-Minute Setup Validity Shadow Publisher"
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DEFAULT_EXPERIMENTAL_DIR / "operator_snapshot.json",
        help="Target experimental operator snapshot file path (default: .stock_bot_runtime/experiments/shadow_30m/operator_snapshot.json)",
    )
    parser.add_argument(
        "--cycles-output",
        type=Path,
        default=None,
        help="Target experimental cycles log (default: <output_dir>/cycles.jsonl)",
    )
    parser.add_argument(
        "--validity-minutes",
        type=float,
        default=DEFAULT_EXPERIMENTAL_VALIDITY_MINUTES,
        help="Setup validity horizon in minutes (default: 30.0)",
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=1.0,
        help="Cadence between publishing cycles in seconds (default: 1.0s)",
    )
    parser.add_argument(
        "--continuous",
        action="store_true",
        help="Run continuously in background, auto-fetching new market observations",
    )

    args = parser.parse_args(argv)

    # Validate output namespace safety
    output_path = validate_experimental_output_dir(args.output)
    cycles_path = validate_experimental_output_dir(
        args.cycles_output or (output_path.parent / "cycles.jsonl")
    )

    print("=" * 70)
    print("STOCK_BOT V1 — NON-CANONICAL EXPERIMENTAL SHADOW PUBLISHER")
    print(f"Experiment ID    : {EXPERIMENT_ID} ({EXPERIMENT_VERSION})")
    print(f"Validity Horizon : {args.validity_minutes:.1f} minutes ({args.validity_minutes * 60.0:.0f}s)")
    print(f"Output Snapshot  : {output_path}")
    print(f"Cycles Journal   : {cycles_path}")
    print(f"Namespace Guard  : ISOLATED (under .stock_bot_runtime/experiments/)")
    print(f"Broker Isolation : STRICT (broker_orders: 0)")
    print("=" * 70)

    cycles_store = ShadowCycleStore(cycles_path)

    if not args.continuous:
        info = publish_experimental_snapshot(
            output_path=output_path,
            cycles_store=cycles_store,
            validity_minutes=args.validity_minutes,
            cadence_seconds=args.interval,
        )
        t_str = datetime.now().strftime("%H:%M:%S")
        ltp_s = format_display_price(info.get("ltp"), prefix="₹", default="None")
        entry_s = format_display_price(info.get("entry"), prefix="₹", default="None")
        target_s = format_display_price(info.get("target"), prefix="₹", default="None")
        rr_s = format_display_ratio(info.get("rr"), suffix="R", default="None")
        print(f"[{t_str}] [SINGLE-CYCLE EXPERIMENT] Snapshot generated:")
        print(f"  Asset: {info.get('symbol', 'UNKNOWN')} | LTP: {ltp_s} | Entry: {entry_s} | Target: {target_s} | R:R: {rr_s}")
        return 0

    while True:
        try:
            info = publish_experimental_snapshot(
                output_path=output_path,
                cycles_store=cycles_store,
                validity_minutes=args.validity_minutes,
                cadence_seconds=args.interval,
            )
            t_str = datetime.now().strftime("%H:%M:%S")
            feed = get_market_feed()
            st = feed.get_session_state()
            m_tag = "LIVE_OPEN" if st.is_open else st.session_status
            ltp_s = format_display_price(info.get("ltp"), prefix="₹", default="None")
            entry_s = format_display_price(info.get("entry"), prefix="₹", default="None")
            target_s = format_display_price(info.get("target"), prefix="₹", default="None")
            rr_s = format_display_ratio(info.get("rr"), suffix="R", default="None")
            print(
                f"[{t_str}] [EXP-30M] [{m_tag}] {info.get('symbol', 'UNKNOWN')}: {ltp_s} | "
                f"Entry: {entry_s} | Target: {target_s} | R:R: {rr_s}"
            )
        except Exception as exc:
            print(f"[{datetime.now().strftime('%H:%M:%S')}] [EXP-PUBLISHER ERROR] {exc}", file=sys.stderr)
        time.sleep(args.interval)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
