#!/usr/bin/env python3
"""Unified Paper Execution Replay CLI for STOCK_BOT V1 (SB-PAPER-01.3.7.3).

Connects the deterministic HistoricalSnapshotStreamer to the UnifiedPaperExecutionLoop
for pure historical paper-trading replay without live broker execution.

Guarantees:
- Replay Mode Only: Live order placement is strictly locked (broker_execution = False).
- Deterministic Clock: Injected authoritative clock strictly tracks each cycle's simulated evaluation time.
- Production Gates: Every cycle traverses standard snapshot adapter, shortlist controller,
  candle ingestion, pending-order tracking, and virtual session accounting gates.
- Fresh Session Scoping: Isolates each session with unique IDs, dedicated append-only JSONL
  journal, and private virtual session ledgers under the target output directory.
- Fail-Closed Collision Guard: Prevents silent overwriting or reuse of finalized session state.
- Graceful Finalization: Squares off open positions at 15:30 IST session close, writes
  audit summaries, and checks open position invariants.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import sys
from typing import Any, Mapping, Sequence

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from paper.virtual_session import (
    VirtualAccountSnapshot,
    VirtualIntradaySession,
    VirtualIntradaySessionConfig,
)
from trading.paper.exit_engine import PaperExitEngine
from trading.paper.execution_loop import (
    ExecutionCycleResult,
    UnifiedPaperExecutionConfig,
    UnifiedPaperExecutionLoop,
)
from trading.paper.paper_journal import PaperJournalWriter
from trading.paper.session_completeness import (
    evaluate_session_completeness,
    SessionCompletenessEvaluation,
)
from trading.paper.snapshot_streamer import (
    HistoricalSnapshotStreamer,
    SnapshotStreamerConfig,
)


def _compute_deterministic_session_id(snapshot_path: Path) -> str:
    """Derive deterministic session ID from snapshot metadata or content hash."""
    resolved = snapshot_path.resolve()
    target_file = resolved / "operator_snapshot.json" if resolved.is_dir() else resolved

    # Calculate SHA256 of the source file
    hasher = hashlib.sha256()
    with open(target_file, "rb") as f:
        hasher.update(f.read())
    file_hash = hasher.hexdigest()[:8].upper()

    # Try extracting session_date from snapshot JSON
    try:
        with open(target_file, "r", encoding="utf-8") as f:
            data = json.load(f)
        date_str = (
            data.get("market", {}).get("session_date")
            or data.get("timestamp", "")[:10].replace("-", "")
        )
        if date_str:
            clean_date = date_str.replace("-", "")
            return f"REPLAY-{clean_date}-{file_hash}"
    except Exception:
        pass

    return f"REPLAY-{file_hash}"


def validate_session_rollover(
    previous_summary: dict[str, Any] | str | Path,
) -> float:
    """Validate that a previous session was cleanly finalized before allowing equity rollover.

    Fails closed if the previous session was interrupted, partial, or unfinalized.
    Returns the previous session's final equity.
    """
    if isinstance(previous_summary, (str, Path)):
        p = Path(previous_summary).resolve()
        if not p.is_file():
            raise FileNotFoundError(f"Previous session summary file not found: {p}")
        data = json.loads(p.read_text(encoding="utf-8"))
    elif isinstance(previous_summary, Mapping):
        data = dict(previous_summary)
    else:
        raise TypeError(f"previous_summary must be a dict or file path, got {type(previous_summary).__name__}")

    prev_id = data.get("session_id", "UNKNOWN")
    is_finalized = data.get("is_finalized", False)
    is_partial = data.get("is_partial", True)
    status = data.get("status", "")
    reason = data.get("completion_reason", "UNKNOWN")

    if not is_finalized or is_partial or status != "COMPLETED_FINALIZED":
        raise RuntimeError(
            f"Cannot carry over equity from unfinalized or interrupted session '{prev_id}': "
            f"status={status!r}, is_finalized={is_finalized}, is_partial={is_partial}, "
            f"reason={reason!r}. Only COMPLETED_FINALIZED sessions can roll equity forward."
        )

    final_equity = data.get("final_equity")
    if final_equity is None or not isinstance(final_equity, (int, float)) or float(final_equity) <= 0:
        raise ValueError(f"Invalid final_equity {final_equity!r} in previous session summary '{prev_id}'")

    return float(final_equity)


def run_unified_paper_replay(
    *,
    snapshot_path: Path | str,
    output_dir: Path | str,
    session_id: str | None = None,
    initial_equity: float = 100_000.0,
    session_open: str = "09:15",
    session_cutoff: str = "15:15",
    session_close: str = "15:30",
    market_timezone: str = "Asia/Kolkata",
    max_bars: int | None = None,
    max_active_slots: int | None = 2,
    latency_seconds: float = 2.0,
    allow_existing_session: bool = False,
    summary_json_path: Path | str | None = None,
    previous_session_summary: dict[str, Any] | str | Path | None = None,
    expected_bar_count: int | None = 75,
    require_terminal_status: bool = True,
) -> dict[str, Any]:
    """Execute a deterministic historical replay session through the unified paper loop.

    Returns:
        Structured dictionary summarizing replay execution metrics, accounting, and file paths.

    Raises:
        ValueError, FileNotFoundError, or RuntimeError on invalid configuration or safety failure.
    """
    if previous_session_summary is not None:
        initial_equity = validate_session_rollover(previous_session_summary)
    # 1. Enforce strict broker isolation invariant
    broker_execution = False
    assert not broker_execution, "broker_execution must be strictly False"

    resolved_snapshot_path = Path(snapshot_path).resolve()
    if not resolved_snapshot_path.exists():
        raise FileNotFoundError(f"Source snapshot path does not exist: {resolved_snapshot_path}")

    out_dir = Path(output_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    # 2. Establish deterministic session ID
    active_session_id = (
        session_id.strip() if session_id and session_id.strip()
        else _compute_deterministic_session_id(resolved_snapshot_path)
    )

    # 3. Collision guard: prevent accidental reuse of finalized or existing session state
    journals_dir = out_dir / "journals"
    journals_dir.mkdir(parents=True, exist_ok=True)
    journal_path = journals_dir / f"{active_session_id}.jsonl"

    virtual_sessions_dir = out_dir / "virtual_sessions"
    virtual_session_output_dir = virtual_sessions_dir / active_session_id

    if not allow_existing_session:
        if journal_path.exists() and journal_path.stat().st_size > 0:
            raise RuntimeError(
                f"Journal already exists for session '{active_session_id}' at {journal_path}. "
                "Use a distinct --session-id or pass --allow-existing-session to resume."
            )
        if virtual_session_output_dir.exists() and any(virtual_session_output_dir.iterdir()):
            raise RuntimeError(
                f"Virtual session directory already exists for '{active_session_id}' at {virtual_session_output_dir}. "
                "Refusing to overwrite prior session ledger."
            )

    # 4. Initialize HistoricalSnapshotStreamer
    streamer_config = SnapshotStreamerConfig(
        timeframe_minutes=5,
        latency_seconds=latency_seconds,
        simulate_live=True,
        max_active_slots=max_active_slots,
        broker_execution=False,
    )
    streamer = HistoricalSnapshotStreamer(
        resolved_snapshot_path,
        config=streamer_config,
    )

    if streamer.total_bars == 0:
        raise ValueError(f"No 5-minute replay bars discovered in snapshot at {resolved_snapshot_path}")

    # 5. Initialize Injected Authoritative Clock
    # Seed clock with first bar timestamp for initialization
    current_simulated_clock: list[datetime] = [streamer._bar_timestamps[0]]

    def authoritative_clock() -> datetime:
        return current_simulated_clock[0]

    # 6. Wire Journal, Exit Engine, Virtual Session, and Unified Loop
    journal_writer = PaperJournalWriter(
        journal_path,
        session_id=active_session_id,
        auto_create_parent=True,
    )

    exit_engine = PaperExitEngine(
        fee_bps=5.0,
        slippage_bps=2.0,
        session_cutoff_time=session_cutoff,
        market_timezone=market_timezone,
    )

    vs_config = VirtualIntradaySessionConfig(
        initial_equity=initial_equity,
        output_dir=virtual_sessions_dir,
        session_id=active_session_id,
        market_timezone=market_timezone,
        session_open="09:15",
        session_close=session_close,
    )
    virtual_session = VirtualIntradaySession(
        exit_engine=exit_engine,
        config=vs_config,
    )

    loop_config = UnifiedPaperExecutionConfig(
        initial_equity=initial_equity,
        session_cutoff_time=session_cutoff,
        session_close_time=session_close,
        market_timezone=market_timezone,
        require_live_market=True,
        broker_execution=False,
    )

    loop = UnifiedPaperExecutionLoop(
        config=loop_config,
        exit_engine=exit_engine,
        virtual_session=virtual_session,
        journal=journal_writer,
        clock=authoritative_clock,
    )

    # 7. Execute Replay Streaming Loop
    bars_processed = 0
    total_setups_admitted = 0
    total_orders_filled = 0
    total_trades_exited = 0
    all_unresolved: list[str] = []
    last_cycle_charts: dict[str, list[dict[str, Any]]] = {}
    cycle_errors: list[str] = []

    for cycle in streamer:
        if max_bars is not None and bars_processed >= max_bars:
            break

        # Advance authoritative clock to this cycle's simulated evaluation time
        current_simulated_clock[0] = cycle.simulated_clock

        cycle_res = loop.process_snapshot(cycle.snapshot_payload)
        bars_processed += 1
        last_cycle_charts = cycle.snapshot_payload.get("views", {}).get("charts", {})

        total_setups_admitted += len(cycle_res.accepted_setups)
        total_orders_filled += len(cycle_res.filled_orders)
        total_trades_exited += len(cycle_res.exited_trades)

        if not cycle_res.success:
            cycle_errors.extend(cycle_res.errors)

    completeness_eval = evaluate_session_completeness(
        raw_snapshot=streamer.raw_snapshot,
        first_candle_ts=streamer.first_bar_timestamp,
        last_candle_ts=streamer.last_bar_timestamp,
        total_bars=streamer.total_bars,
        bars_processed=bars_processed,
        max_bars=max_bars,
        session_open=session_open,
        session_close=session_close,
        expected_bar_count=expected_bar_count,
        require_terminal_status=require_terminal_status,
    )
    is_partial = not completeness_eval.is_complete

    ledger_file: Path | None = None
    account_summary_file: Path | None = None
    partial_ledger_file: Path | None = None

    if not is_partial:
        # 8. Graceful Finalization at 15:30 Session Close (Complete Replay Only)
        final_prices: dict[str, float] = {}
        for sym, bar_list in last_cycle_charts.items():
            if bar_list:
                final_prices[sym] = float(bar_list[-1]["close"])

        loop.finalize_session(prices=final_prices)

        # 9. Verify Finalization and Post-Run State
        if not loop.is_finalized:
            raise RuntimeError(f"Session '{active_session_id}' failed to finalize cleanly")

        ledger_file = virtual_session_output_dir / "account_ledger.jsonl"
        account_summary_file = virtual_session_output_dir / "account_summary.json"
        total_trades_exited = len(loop.completed_outcomes)
    else:
        # 8b. Partial / Interrupted Diagnostic Replay Safeguard:
        # Do NOT silently finalize session as normal complete session.
        # Preserve unfinalized state, open positions, crash recovery, and journal integrity.
        # Do NOT call loop.finalize_session().
        # Do NOT represent partial/interrupted results as a complete-day trading ledger.
        partial_ledger_file = virtual_session_output_dir / "partial_account_ledger.jsonl"
        if virtual_session.snapshots:
            virtual_session_output_dir.mkdir(parents=True, exist_ok=True)
            with partial_ledger_file.open("w", encoding="utf-8") as handle:
                for snapshot in virtual_session.snapshots:
                    handle.write(
                        json.dumps(
                            {
                                "timestamp": snapshot.timestamp.isoformat(),
                                "equity": snapshot.equity,
                                "realized_pnl": snapshot.realized_pnl,
                                "unrealized_pnl": snapshot.unrealized_pnl,
                                "gross_exposure": snapshot.gross_exposure,
                                "open_positions": snapshot.open_positions,
                            },
                            sort_keys=True,
                        )
                        + "\n"
                    )
        total_trades_exited = len(loop.completed_outcomes)

    final_snapshot: VirtualAccountSnapshot | None = (
        virtual_session.snapshots[-1] if virtual_session.snapshots else None
    )

    final_equity = final_snapshot.equity if final_snapshot else initial_equity
    realized_pnl = final_snapshot.realized_pnl if final_snapshot else 0.0
    unrealized_pnl = final_snapshot.unrealized_pnl if final_snapshot else 0.0
    open_positions_count = len(loop.open_positions)
    pending_setups_count = len(loop.pending_setups)

    # Verify source integrity
    streamer.verify_source_integrity()

    # 10. Assemble Structured Summary
    status_str: str
    session_mode_str: str
    if is_partial:
        if completeness_eval.reason == "USER_REQUESTED_MAX_BARS":
            session_mode_str = "PARTIAL_DIAGNOSTIC"
            status_str = "PARTIAL_DIAGNOSTIC" if len(cycle_errors) == 0 else "PARTIAL_DIAGNOSTIC_WITH_ERRORS"
        else:
            session_mode_str = "PARTIAL_INTERRUPTED"
            status_str = "PARTIAL_INTERRUPTED" if len(cycle_errors) == 0 else "PARTIAL_INTERRUPTED_WITH_ERRORS"
    else:
        session_mode_str = "COMPLETE_SESSION"
        status_str = "COMPLETED_FINALIZED" if len(cycle_errors) == 0 else "COMPLETED_WITH_ERRORS"

    summary: dict[str, Any] = {
        "session_id": active_session_id,
        "session_mode": session_mode_str,
        "status": status_str,
        "is_partial": is_partial,
        "is_finalized": not is_partial,
        "completion_reason": completeness_eval.reason,
        "completeness_evaluation": completeness_eval.to_dict(),
        "snapshot_path": str(resolved_snapshot_path),
        "output_dir": str(out_dir),
        "bars_processed": bars_processed,
        "total_bars_available": streamer.total_bars,
        "symbols": list(streamer.symbols),
        "setups_admitted": total_setups_admitted,
        "orders_filled": total_orders_filled,
        "trades_exited": total_trades_exited,
        "completed_outcomes_count": len(loop.completed_outcomes),
        "open_positions_remaining": open_positions_count,
        "pending_setups_remaining": pending_setups_count,
        "initial_equity": initial_equity,
        "final_equity": final_equity,
        "realized_pnl": realized_pnl,
        "unrealized_pnl": unrealized_pnl,
        "return_pct": ((final_equity - initial_equity) / initial_equity) * 100.0,
        "journal_file": str(journal_path),
        "ledger_file": str(ledger_file) if ledger_file else None,
        "partial_ledger_file": str(partial_ledger_file) if partial_ledger_file and partial_ledger_file.exists() else None,
        "account_summary_file": str(account_summary_file) if account_summary_file else None,
        "errors": cycle_errors,
        "broker_execution": False,
    }

    # Persist summary JSON
    default_summary_path = out_dir / f"{active_session_id}_summary.json"
    target_summary_path = Path(summary_json_path) if summary_json_path else default_summary_path
    target_summary_path.parent.mkdir(parents=True, exist_ok=True)
    target_summary_path.write_text(json.dumps(summary, indent=2, sort_keys=True), encoding="utf-8")
    summary["summary_file"] = str(target_summary_path)

    return summary


def main(argv: Sequence[str] | None = None) -> int:
    """CLI entrypoint for running unified paper replay."""
    parser = argparse.ArgumentParser(
        description="Unified Paper Execution Replay CLI for STOCK_BOT V1 (Replay Only).",
    )
    parser.add_argument(
        "--snapshot-path",
        type=str,
        required=True,
        help="Path to recorded operator snapshot JSON file or directory containing operator_snapshot.json.",
    )
    parser.add_argument(
        "--output-dir",
        type=str,
        required=True,
        help="Directory where journal, virtual account ledger, and replay summaries will be saved.",
    )
    parser.add_argument(
        "--session-id",
        type=str,
        default=None,
        help="Deterministic session ID. Defaults to REPLAY-<date>-<hash> derived from snapshot.",
    )
    parser.add_argument(
        "--initial-equity",
        type=float,
        default=100_000.0,
        help="Initial capital allocated to the virtual session (default: 100000.0).",
    )
    parser.add_argument(
        "--session-cutoff",
        type=str,
        default="15:15",
        help="Square-off cutoff time (HH:MM IST, default: 15:15).",
    )
    parser.add_argument(
        "--session-close",
        type=str,
        default="15:30",
        help="Market session close time (HH:MM IST, default: 15:30).",
    )
    parser.add_argument(
        "--max-bars",
        type=int,
        default=None,
        help="Limit the replay to a maximum number of 5-minute bars.",
    )
    parser.add_argument(
        "--max-active-slots",
        type=int,
        default=2,
        help="Maximum concurrent active setups in shortlist (default: 2, matching live review).",
    )
    parser.add_argument(
        "--latency-seconds",
        type=float,
        default=2.0,
        help="Simulated publisher ingestion latency in seconds (default: 2.0).",
    )
    parser.add_argument(
        "--allow-existing-session",
        action="store_true",
        default=False,
        help="Allow running into an existing session directory (default: False, fails closed on collision).",
    )
    parser.add_argument(
        "--rollover-from",
        type=str,
        default=None,
        help="Path to previous session summary JSON. Fails closed if the previous session was unfinalized or interrupted.",
    )
    parser.add_argument(
        "--session-open",
        type=str,
        default="09:15",
        help="Market session open time (HH:MM IST, default: 09:15).",
    )
    parser.add_argument(
        "--expected-bars",
        type=int,
        default=75,
        help="Expected total 5-minute bars for a complete session (default: 75). Pass 0 to disable count check.",
    )
    parser.add_argument(
        "--summary-json",
        type=str,
        default=None,
        help="Custom destination path for execution summary JSON output.",
    )

    args = parser.parse_args(argv)

    try:
        exp_bars = args.expected_bars if args.expected_bars > 0 else None
        summary = run_unified_paper_replay(
            snapshot_path=args.snapshot_path,
            output_dir=args.output_dir,
            session_id=args.session_id,
            initial_equity=args.initial_equity,
            session_open=args.session_open,
            session_cutoff=args.session_cutoff,
            session_close=args.session_close,
            max_bars=args.max_bars,
            max_active_slots=args.max_active_slots,
            latency_seconds=args.latency_seconds,
            allow_existing_session=args.allow_existing_session,
            summary_json_path=args.summary_json,
            previous_session_summary=args.rollover_from,
            expected_bar_count=exp_bars,
        )

        print("\n" + "=" * 65)
        if summary["is_finalized"]:
            print("STOCK_BOT V1 — Unified Paper Replay Complete")
        else:
            print("STOCK_BOT V1 — Unified Paper Replay PARTIAL (Diagnostic Only)")
        print("=" * 65)
        print(f"Session ID:         {summary['session_id']}")
        print(f"Session Mode:       {summary['session_mode']}")
        print(f"Status:             {summary['status']}")
        bars_suffix = "" if not summary.get("is_partial") else " (PARTIAL / TRUNCATED)"
        print(f"Bars Processed:     {summary['bars_processed']} / {summary['total_bars_available']}{bars_suffix}")
        print(f"Symbols:            {', '.join(summary['symbols'])}")
        print(f"Setups Admitted:    {summary['setups_admitted']}")
        print(f"Orders Filled:      {summary['orders_filled']}")
        print(f"Trades Exited:      {summary['trades_exited']}")
        print(f"Open Positions:     {summary['open_positions_remaining']}")
        print(f"Pending Setups:     {summary['pending_setups_remaining']}")
        print("-" * 65)
        print(f"Initial Equity:     ₹{summary['initial_equity']:,.2f}")
        print(f"Final Equity:       ₹{summary['final_equity']:,.2f}")
        print(f"Realized P&L:       ₹{summary['realized_pnl']:+,.2f} ({summary['return_pct']:+.2f}%)")
        print(f"Unrealized P&L:     ₹{summary['unrealized_pnl']:+,.2f}")
        print(f"Broker Orders:      0 (broker_execution = False enforced)")
        print("-" * 65)
        journal_suffix = " (FINALIZED)" if summary["is_finalized"] else " (UNFINALIZED)"
        print(f"Journal File:       {summary['journal_file']}{journal_suffix}")
        ledger_display = summary.get('ledger_file') or summary.get('partial_ledger_file') or 'None (partial diagnostic replay)'
        print(f"Ledger File:        {ledger_display}")
        print(f"Summary JSON:       {summary['summary_file']}")
        print("=" * 65 + "\n")

        return 0
    except Exception as exc:
        print(f"\nERROR: Replay failed with exception: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
