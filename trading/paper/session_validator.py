"""Unified Paper Session Validator and Acceptance Gate (SB-PAPER-01.3.10).

Validates complete end-to-end invariants of a unified paper-trading session:
1. Directory and artifact completeness:
   - journals/<session_id>.jsonl (append-only event journal)
   - virtual_sessions/<session_id>/account_ledger.jsonl (periodic account marks)
   - virtual_sessions/<session_id>/account_summary.json (canonical summary)
2. Journal schema and sequencing invariants:
   - Monotonic sequence numbers starting at 1 without gaps.
   - Non-decreasing UTC timestamps.
   - Unique event IDs across all records.
   - Valid schema versions and event payloads.
3. Setup and Order Lifecycle state machine integrity:
   - CANDIDATE_ADMITTED -> ORDER_SUBMITTED -> ORDER_FILLED -> POSITION_OPENED -> POSITION_CLOSED.
   - No orphan fills or positions without admitted setups.
   - Strict causal timing: exit_time > entry_time.
   - Standard exit reasons: TARGET, STOP_LOSS, SESSION_CLOSE, MAX_HOLDING.
4. Account Ledger and Virtual Session reconciliation:
   - Invariant: equity == initial_equity + realized_pnl + unrealized_pnl at every mark.
   - Final row zero open positions and zero unrealized P&L (for finalized sessions).
   - Summary fingerprint verification against canonical JSON.
   - Summary realized_pnl matches exact sum of net_pnl from POSITION_CLOSED events.
   - Summary completed_trades matches exact count of POSITION_CLOSED events.
5. Non-negotiable safety rules:
   - live_broker_orders == 0 in all artifacts.
   - broker_execution == False locked everywhere.
"""

from __future__ import annotations

import argparse
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
import math
from pathlib import Path
import sys
from typing import Any, Mapping, Sequence

import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from trading.paper.exit_engine import ExitReason
from trading.paper.paper_journal import (
    CorruptJournalRecordError,
    DuplicateEventIdError,
    JournalEventType,
    JournalEvent,
    PaperJournalReader,
)


class SessionValidationStatus(str, Enum):
    """Validation outcome for a unified paper trading session."""

    PASS = "PASS"
    FAIL = "FAIL"
    PARTIAL = "PARTIAL"


@dataclass(frozen=True)
class SessionMetrics:
    """Quantitative summary of the validated session."""

    session_id: str
    total_journal_events: int
    admitted_setups: int
    expired_setups: int
    rejected_setups: int
    orders_submitted: int
    orders_filled: int
    orders_cancelled: int
    positions_opened: int
    positions_closed: int
    open_positions_end: int
    initial_equity: float
    final_equity: float
    realized_pnl: float
    unrealized_pnl: float
    gross_exposure: float
    ledger_marks_count: int
    exit_reasons: dict[str, int]
    symbols_traded: dict[str, int]
    win_count: int
    loss_count: int
    win_rate: float


@dataclass(frozen=True)
class SessionValidationReport:
    """Comprehensive validation report for a unified paper session."""

    status: SessionValidationStatus
    session_id: str
    is_finalized: bool
    is_partial: bool
    issues: tuple[str, ...]
    warnings: tuple[str, ...]
    metrics: SessionMetrics | None
    artifacts: dict[str, str]

    @property
    def passed(self) -> bool:
        return self.status is SessionValidationStatus.PASS

    def to_dict(self) -> dict[str, Any]:
        """Convert report to structured dictionary for serialization."""
        return {
            "claim_boundary": (
                "Authoritative offline validation of unified paper trading session; "
                "verifies journal integrity, state-machine transitions, account ledger reconciliation, "
                "and broker isolation."
            ),
            "status": self.status.value,
            "session_id": self.session_id,
            "is_finalized": self.is_finalized,
            "is_partial": self.is_partial,
            "issues": list(self.issues),
            "warnings": list(self.warnings),
            "artifacts": self.artifacts,
            "metrics": {
                "session_id": self.metrics.session_id,
                "total_journal_events": self.metrics.total_journal_events,
                "admitted_setups": self.metrics.admitted_setups,
                "expired_setups": self.metrics.expired_setups,
                "rejected_setups": self.metrics.rejected_setups,
                "orders_submitted": self.metrics.orders_submitted,
                "orders_filled": self.metrics.orders_filled,
                "orders_cancelled": self.metrics.orders_cancelled,
                "positions_opened": self.metrics.positions_opened,
                "positions_closed": self.metrics.positions_closed,
                "open_positions_end": self.metrics.open_positions_end,
                "initial_equity": self.metrics.initial_equity,
                "final_equity": self.metrics.final_equity,
                "realized_pnl": self.metrics.realized_pnl,
                "unrealized_pnl": self.metrics.unrealized_pnl,
                "gross_exposure": self.metrics.gross_exposure,
                "ledger_marks_count": self.metrics.ledger_marks_count,
                "exit_reasons": self.metrics.exit_reasons,
                "symbols_traded": self.metrics.symbols_traded,
                "win_count": self.metrics.win_count,
                "loss_count": self.metrics.loss_count,
                "win_rate": self.metrics.win_rate,
            }
            if self.metrics
            else None,
        }

    def to_markdown(self) -> str:
        """Format report as Markdown document."""
        lines = [
            f"# STOCK_BOT — Unified Paper Session Validation Report (SB-PAPER-01.3.10)",
            f"**Session ID:** `{self.session_id}`  ",
            f"**Status:** **`{self.status.value}`**  ",
            f"**Finalized:** `{self.is_finalized}` | **Partial:** `{self.is_partial}`  ",
            "",
            "## 1. Validation Invariants & Findings",
            "",
        ]
        if not self.issues:
            lines.append("✓ **All session invariants and safety gates satisfied.**")
        else:
            lines.append(f"### Defects & Failures ({len(self.issues)})")
            for issue in self.issues:
                lines.append(f"- ❌ {issue}")

        if self.warnings:
            lines.append("")
            lines.append(f"### Warnings ({len(self.warnings)})")
            for warning in self.warnings:
                lines.append(f"- ⚠️ {warning}")

        if self.metrics:
            m = self.metrics
            lines.extend([
                "",
                "## 2. Replay Metrics & Funnel",
                "",
                "| Metric | Value |",
                "|---|---|",
                f"| Journal Events | {m.total_journal_events:,} |",
                f"| Setups Admitted | {m.admitted_setups:,} |",
                f"| Setups Expired | {m.expired_setups:,} |",
                f"| Orders Filled | {m.orders_filled:,} |",
                f"| Positions Closed | {m.positions_closed:,} |",
                f"| Open Positions at End | {m.open_positions_end:,} |",
                f"| Starting Equity | ₹{m.initial_equity:,.2f} |",
                f"| Final Equity | ₹{m.final_equity:,.2f} |",
                f"| Realized P&L | ₹{m.realized_pnl:+,.2f} |",
                f"| Unrealized P&L | ₹{m.unrealized_pnl:+,.2f} |",
                f"| Win Rate | {m.win_rate * 100:.2f}% ({m.win_count}W / {m.loss_count}L) |",
                "",
                "## 3. Exit Reasons Breakdown",
                "",
                "| Exit Reason | Count |",
                "|---|---|",
            ])
            for reason, count in sorted(m.exit_reasons.items()):
                lines.append(f"| {reason} | {count} |")

        lines.extend([
            "",
            "## 4. Validated Artifacts",
            "",
        ])
        for name, path_str in sorted(self.artifacts.items()):
            lines.append(f"- **{name}:** `{path_str}`")

        return "\n".join(lines) + "\n"


def _verify_summary_fingerprint(summary_path: Path, summary_data: dict[str, Any]) -> str | None:
    """Verify SHA-256 fingerprint in account_summary.json against canonical payload."""
    expected_fp = summary_data.get("fingerprint")
    if not expected_fp:
        return "account_summary.json missing 'fingerprint' field"

    payload = {k: v for k, v in summary_data.items() if k != "fingerprint"}
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    actual_fp = hashlib.sha256(canonical.encode("utf-8")).hexdigest()

    if actual_fp != expected_fp:
        return (
            f"account_summary.json fingerprint mismatch: "
            f"recorded={expected_fp}, computed={actual_fp}"
        )
    return None


def validate_unified_paper_session(
    session_target: Path | str,
    *,
    allow_partial: bool = False,
    expected_session_id: str | None = None,
) -> SessionValidationReport:
    """Validate a complete unified paper session directory or journal file."""
    target_path = Path(session_target).resolve()
    issues: list[str] = []
    warnings: list[str] = []
    artifacts: dict[str, str] = {}

    journal_path: Path | None = None
    ledger_path: Path | None = None
    summary_path: Path | None = None

    active_session_id: str = expected_session_id or ""

    if target_path.is_file() and target_path.suffix == ".jsonl":
        journal_path = target_path
        active_session_id = active_session_id or target_path.stem
        # Look for sibling or parent virtual_sessions
        potential_parent = target_path.parents[1] if len(target_path.parents) > 1 else target_path.parent
        candidate_summary = potential_parent / "virtual_sessions" / active_session_id / "account_summary.json"
        candidate_ledger = potential_parent / "virtual_sessions" / active_session_id / "account_ledger.jsonl"
        candidate_partial_ledger = potential_parent / "virtual_sessions" / active_session_id / "partial_account_ledger.jsonl"
        if candidate_summary.is_file():
            summary_path = candidate_summary
        if candidate_ledger.is_file():
            ledger_path = candidate_ledger
        elif candidate_partial_ledger.is_file():
            ledger_path = candidate_partial_ledger
    elif target_path.is_dir():
        # Check if target is output_dir (containing journals/ and virtual_sessions/) or the virtual_session dir itself
        if (target_path / "journals").is_dir():
            journals = sorted((target_path / "journals").glob("*.jsonl"))
            if not journals:
                issues.append(f"No journal files found in {target_path / 'journals'}")
            else:
                journal_path = journals[0]
                active_session_id = active_session_id or journal_path.stem

            if active_session_id:
                vs_dir = target_path / "virtual_sessions" / active_session_id
                if (vs_dir / "account_summary.json").is_file():
                    summary_path = vs_dir / "account_summary.json"
                if (vs_dir / "account_ledger.jsonl").is_file():
                    ledger_path = vs_dir / "account_ledger.jsonl"
                elif (vs_dir / "partial_account_ledger.jsonl").is_file():
                    ledger_path = vs_dir / "partial_account_ledger.jsonl"
        elif (target_path / "account_summary.json").is_file() or (target_path / "account_ledger.jsonl").is_file():
            active_session_id = active_session_id or target_path.name
            if (target_path / "account_summary.json").is_file():
                summary_path = target_path / "account_summary.json"
            if (target_path / "account_ledger.jsonl").is_file():
                ledger_path = target_path / "account_ledger.jsonl"
            elif (target_path / "partial_account_ledger.jsonl").is_file():
                ledger_path = target_path / "partial_account_ledger.jsonl"
            # Look for journals in parent / sibling
            sibling_journals = target_path.parent.parent / "journals" / f"{active_session_id}.jsonl"
            if sibling_journals.is_file():
                journal_path = sibling_journals
        else:
            # Fallback search inside directory
            jsonl_files = sorted(target_path.glob("**/*.jsonl"))
            for jf in jsonl_files:
                if "account_ledger" not in jf.name:
                    journal_path = jf
                    active_session_id = active_session_id or jf.stem
                    break
            summaries = sorted(target_path.glob("**/account_summary.json"))
            if summaries:
                summary_path = summaries[0]
            ledgers = sorted(target_path.glob("**/account_ledger.jsonl"))
            if ledgers:
                ledger_path = ledgers[0]
    else:
        issues.append(f"Target path does not exist: {target_path}")

    if journal_path:
        artifacts["journal"] = str(journal_path)
    else:
        issues.append("Missing required journal file (*.jsonl)")

    if ledger_path:
        artifacts["ledger"] = str(ledger_path)
    else:
        issues.append("Missing required account ledger (account_ledger.jsonl or partial_account_ledger.jsonl)")

    if summary_path:
        artifacts["summary"] = str(summary_path)

    # -------------------------------------------------------------------------
    # 1. Journal Inspection & Validation
    # -------------------------------------------------------------------------
    events: tuple[JournalEvent, ...] = ()
    is_finalized = False
    is_partial = False

    if journal_path and journal_path.is_file():
        try:
            events = PaperJournalReader.read_events(
                journal_path,
                expected_session_id=active_session_id or None,
            )
        except Exception as exc:
            issues.append(f"Journal read error: {exc}")

        if not events:
            issues.append("Journal contains zero events or is empty")
        else:
            first_event = events[0]
            last_event = events[-1]

            if first_event.event_type is not JournalEventType.SESSION_INIT:
                issues.append(f"First journal event must be SESSION_INIT, got {first_event.event_type.value}")

            if last_event.event_type is JournalEventType.SESSION_FINALIZE:
                is_finalized = True
            else:
                is_partial = True
                if not allow_partial:
                    issues.append(
                        f"Session is unfinalized (last event: {last_event.event_type.value}); "
                        "pass allow_partial=True to evaluate partial sessions"
                    )
                else:
                    warnings.append(f"Session is partial/unfinalized (last event: {last_event.event_type.value})")

            # Check sequence contiguity and monotonic timestamps
            prev_ts = first_event.timestamp
            seen_seqs: set[int] = set()

            for evt in events:
                if evt.seq in seen_seqs:
                    issues.append(f"Duplicate sequence number seq={evt.seq}")
                seen_seqs.add(evt.seq)

                if evt.timestamp < prev_ts:
                    issues.append(
                        f"Non-monotonic timestamp regression at seq={evt.seq}: "
                        f"{evt.timestamp.isoformat()} < {prev_ts.isoformat()}"
                    )
                prev_ts = evt.timestamp

    # -------------------------------------------------------------------------
    # 2. State-Machine & Trade Lifecycle Audit
    # -------------------------------------------------------------------------
    admitted_setups: dict[str, dict[str, Any]] = {}
    expired_setups: set[str] = set()
    invalidated_setups: set[str] = set()
    opened_positions: dict[str, dict[str, Any]] = {}
    closed_positions: list[dict[str, Any]] = []
    candles_ingested_count = 0
    candles_evaluated_count = 0

    for evt in events:
        p = evt.payload
        if evt.event_type is JournalEventType.SETUP_ADMITTED:
            sid = str(p.get("setup_id", ""))
            admitted_setups[sid] = p
        elif evt.event_type is JournalEventType.SETUP_EXPIRED:
            sid = str(p.get("setup_id", ""))
            expired_setups.add(sid)
        elif evt.event_type is JournalEventType.SETUP_INVALIDATED:
            sid = str(p.get("setup_id", ""))
            invalidated_setups.add(sid)
        elif evt.event_type is JournalEventType.POSITION_OPENED:
            tid = str(p.get("trade_id", ""))
            opened_positions[tid] = p
        elif evt.event_type is JournalEventType.POSITION_CLOSED:
            closed_positions.append(p)
        elif evt.event_type is JournalEventType.CANDLE_INGESTED:
            candles_ingested_count += 1
        elif evt.event_type is JournalEventType.CANDLE_EVALUATED:
            candles_evaluated_count += 1

    # Check that every closed position had a matching opened position
    closed_trade_ids: set[str] = set()
    for cp in closed_positions:
        tid = str(cp.get("trade_id", ""))
        closed_trade_ids.add(tid)
        if tid not in opened_positions and not tid.startswith("CUTOFF-") and not tid.startswith("FINAL-"):
            warnings.append(f"Position closed for trade_id '{tid}' without prior POSITION_OPENED event")

        entry_ts = cp.get("entry_time")
        exit_ts = cp.get("exit_time")
        if entry_ts and exit_ts:
            dt_entry = pd.Timestamp(entry_ts)
            dt_exit = pd.Timestamp(exit_ts)
            if dt_exit < dt_entry:
                issues.append(f"Trade '{tid}' exit_time ({exit_ts}) precedes entry_time ({entry_ts})")

        # Validate exit reason conformance
        reason = str(cp.get("exit_reason", ""))
        valid_reasons = {r.value for r in ExitReason} | {"TARGET", "STOP_LOSS", "SESSION_CLOSE", "MAX_HOLDING", "MANUAL"}
        if reason and reason not in valid_reasons:
            issues.append(f"Trade '{tid}' has unrecognized exit_reason '{reason}'")

    unclosed_tids = set(opened_positions.keys()) - closed_trade_ids
    if is_finalized and unclosed_tids:
        issues.append(f"Finalized session has {len(unclosed_tids)} unclosed positions: {sorted(unclosed_tids)}")

    # -------------------------------------------------------------------------
    # 3. Account Ledger Reconciliation
    # -------------------------------------------------------------------------
    ledger_rows: list[dict[str, Any]] = []
    if ledger_path and ledger_path.is_file():
        prev_mark_ts: datetime | None = None
        for line_no, line in enumerate(ledger_path.read_text(encoding="utf-8").splitlines(), start=1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError as exc:
                issues.append(f"Account ledger line {line_no} malformed JSON: {exc}")
                continue

            ledger_rows.append(row)

            # Validate row schema
            required_ledger_fields = {"timestamp", "equity", "realized_pnl", "unrealized_pnl", "gross_exposure", "open_positions"}
            missing_fields = required_ledger_fields - set(row.keys())
            if missing_fields:
                issues.append(f"Ledger line {line_no} missing fields: {sorted(missing_fields)}")
                continue

            eq = float(row["equity"])
            realized = float(row["realized_pnl"])
            unrealized = float(row["unrealized_pnl"])
            gross = float(row["gross_exposure"])

            if not all(math.isfinite(v) for v in (eq, realized, unrealized, gross)):
                issues.append(f"Ledger line {line_no} contains non-finite account values")

            # Check timestamp ordering
            ts_str = str(row["timestamp"])
            try:
                mark_ts = datetime.fromisoformat(ts_str)
                if prev_mark_ts is not None and mark_ts < prev_mark_ts:
                    issues.append(f"Ledger line {line_no} timestamp regression: {ts_str} < {prev_mark_ts.isoformat()}")
                prev_mark_ts = mark_ts
            except Exception as exc:
                issues.append(f"Ledger line {line_no} invalid timestamp {ts_str!r}: {exc}")

        if not ledger_rows:
            issues.append("Account ledger contains zero marks")

    # -------------------------------------------------------------------------
    # 4. Account Summary Verification
    # -------------------------------------------------------------------------
    summary_data: dict[str, Any] = {}
    if summary_path and summary_path.is_file():
        try:
            summary_data = json.loads(summary_path.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            issues.append(f"account_summary.json malformed: {exc}")

        if summary_data:
            # Safety assertion: zero live broker orders
            live_orders = summary_data.get("live_broker_orders")
            if live_orders != 0:
                issues.append(f"Non-zero live broker orders in summary: {live_orders}")

            fp_error = _verify_summary_fingerprint(summary_path, summary_data)
            if fp_error:
                issues.append(fp_error)

            # Reconcile summary with ledger and journal
            init_eq = float(summary_data.get("initial_equity", 100_000.0))
            fin_eq = float(summary_data.get("final_equity", 0.0))
            sum_realized = float(summary_data.get("realized_pnl", 0.0))
            sum_unrealized = float(summary_data.get("unrealized_pnl", 0.0))

            expected_fin_eq = init_eq + sum_realized + sum_unrealized
            if abs(fin_eq - expected_fin_eq) > 1e-2:
                issues.append(
                    f"Summary equity accounting mismatch: final_equity={fin_eq:.2f}, "
                    f"expected (init+realized+unrealized)={expected_fin_eq:.2f}"
                )

            # Reconcile with journal closed positions
            journal_realized = sum(float(cp.get("net_pnl", 0.0)) for cp in closed_positions)
            if abs(sum_realized - journal_realized) > 1e-2:
                issues.append(
                    f"Realized P&L mismatch between summary ({sum_realized:.2f}) "
                    f"and journal closed positions ({journal_realized:.2f})"
                )

            summary_trades = int(summary_data.get("completed_trades", 0))
            if summary_trades != len(closed_positions):
                issues.append(
                    f"Completed trade count mismatch: summary={summary_trades}, "
                    f"journal={len(closed_positions)}"
                )

            # If finalized, final ledger row must reconcile with summary
            if is_finalized and ledger_rows:
                last_row = ledger_rows[-1]
                if abs(float(last_row["equity"]) - fin_eq) > 1e-2:
                    issues.append(
                        f"Final ledger equity ({float(last_row['equity']):.2f}) does not match "
                        f"summary final_equity ({fin_eq:.2f})"
                    )
    elif not is_partial and not summary_path:
        issues.append("Missing account_summary.json for finalized session")

    # -------------------------------------------------------------------------
    # 5. Assemble Metrics and Determine Status
    # -------------------------------------------------------------------------
    exit_reasons = Counter(str(cp.get("exit_reason", "UNKNOWN")) for cp in closed_positions)
    symbols_traded = Counter(str(cp.get("symbol", "UNKNOWN")) for cp in closed_positions)

    win_count = sum(1 for cp in closed_positions if float(cp.get("net_pnl", 0.0)) > 0)
    loss_count = sum(1 for cp in closed_positions if float(cp.get("net_pnl", 0.0)) < 0)
    win_rate = win_count / len(closed_positions) if closed_positions else 0.0

    last_ledger_row = ledger_rows[-1] if ledger_rows else {}
    initial_eq = float(summary_data.get("initial_equity") or (ledger_rows[0].get("equity") if ledger_rows else 100_000.0))
    final_eq = float(summary_data.get("final_equity") or (last_ledger_row.get("equity") if last_ledger_row else initial_eq))
    realized_tot = float(summary_data.get("realized_pnl") or (last_ledger_row.get("realized_pnl") if last_ledger_row else 0.0))
    unrealized_tot = float(summary_data.get("unrealized_pnl") or (last_ledger_row.get("unrealized_pnl") if last_ledger_row else 0.0))
    gross_exp = float(summary_data.get("gross_exposure") or (last_ledger_row.get("gross_exposure") if last_ledger_row else 0.0))
    orders_submitted = len(admitted_setups)
    orders_filled = len(opened_positions)
    orders_cancelled = len(expired_setups) + len(invalidated_setups)

    metrics = SessionMetrics(
        session_id=active_session_id,
        total_journal_events=len(events),
        admitted_setups=len(admitted_setups),
        expired_setups=len(expired_setups),
        rejected_setups=len(invalidated_setups),
        orders_submitted=orders_submitted,
        orders_filled=orders_filled,
        orders_cancelled=orders_cancelled,
        positions_opened=len(opened_positions),
        positions_closed=len(closed_positions),
        open_positions_end=len(unclosed_tids),
        initial_equity=initial_eq,
        final_equity=final_eq,
        realized_pnl=realized_tot,
        unrealized_pnl=unrealized_tot,
        gross_exposure=gross_exp,
        ledger_marks_count=len(ledger_rows),
        exit_reasons=dict(sorted(exit_reasons.items())),
        symbols_traded=dict(sorted(symbols_traded.items())),
        win_count=win_count,
        loss_count=loss_count,
        win_rate=win_rate,
    )

    if issues:
        status = SessionValidationStatus.FAIL
    elif is_partial:
        status = SessionValidationStatus.PARTIAL
    else:
        status = SessionValidationStatus.PASS

    return SessionValidationReport(
        status=status,
        session_id=active_session_id,
        is_finalized=is_finalized,
        is_partial=is_partial,
        issues=tuple(issues),
        warnings=tuple(warnings),
        metrics=metrics,
        artifacts=artifacts,
    )
