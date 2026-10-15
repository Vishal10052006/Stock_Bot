#!/usr/bin/env python3
"""Offline validator for STOCK_BOT append-only shadow cycles journal.

Validates that:
1. Every cycle record conforms to the shadow evidence schema.
2. Timestamps are strictly non-decreasing (chronological ordering).
3. Cycle IDs are unique (zero duplicates).
4. No malformed or truncated lines exist without explicit reporting.
5. Session covers the regular NSE trading window (09:15 to 15:30 IST).
6. Cadence gaps do not exceed allowable thresholds based on configured interval.
7. Configured universe symbols are evaluated in each cycle.
8. Every WAIT signal has strictly null actionable trade levels.
9. Distinguishes POST_MARKET_INACTIVE from genuine FEED_ERROR or EVIDENCE_WRITE_ERROR.

Exit Codes:
  0: PASS (All validation gates satisfied)
  1: FAIL (Defects, corrupted lines, duplicate cycles, or broken safety contracts)
  2: PARTIAL (Incomplete session coverage or excessive cadence gaps)
"""

from __future__ import annotations

import argparse
from datetime import datetime, time, timezone
import json
from pathlib import Path
import sys
from typing import Any
from zoneinfo import ZoneInfo

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from journal.shadow_cycles import (
    IST,
    ShadowCycleRecord,
    ShadowCycleStore,
    V1_CANONICAL_11_GATES,
)

DEFAULT_UNIVERSE = ("ITC", "RELIANCE", "HDFCBANK", "TCS", "EICHERMOT")
NSE_SESSION_OPEN = time(9, 15, 0)
NSE_SESSION_CLOSE = time(15, 30, 0)


def validate_shadow_cycles(
    cycles_path: Path,
    *,
    expected_cadence: float | None = None,
    expected_universe: tuple[str, ...] | None = None,
    require_full_session: bool = True,
    max_gap_multiplier: float = 3.0,
    max_gap_seconds_floor: float = 15.0,
) -> dict[str, Any]:
    store = ShadowCycleStore(cycles_path)
    records, malformed_lines = store.read_records()

    report: dict[str, Any] = {
        "cycles_path": str(cycles_path),
        "total_records": len(records),
        "malformed_lines_count": len(malformed_lines),
        "malformed_lines": malformed_lines,
        "duplicate_cycle_ids": [],
        "chronological_violations": [],
        "session_coverage": {},
        "cadence_analysis": {},
        "universe_coverage": {},
        "gate_consistency_violations": [],
        "error_summary": {},
        "verdict": "FAIL",
        "verdict_reasons": [],
    }

    if malformed_lines:
        report["verdict_reasons"].append(
            f"Found {len(malformed_lines)} malformed/corrupted line(s) in journal"
        )

    if not records:
        report["verdict_reasons"].append("No valid cycle records found in journal")
        return report

    # 1. Duplicate Cycle IDs and Chronological Ordering
    seen_ids: set[str] = set()
    dup_ids: list[str] = []
    chrono_violations: list[str] = []
    prev_dt: datetime | None = None

    for idx, r in enumerate(records):
        if r.cycle_id in seen_ids:
            dup_ids.append(r.cycle_id)
        seen_ids.add(r.cycle_id)

        try:
            curr_dt = datetime.fromisoformat(r.timestamp_utc)
        except Exception as exc:
            chrono_violations.append(f"Cycle {r.cycle_id}: invalid UTC timestamp {r.timestamp_utc}")
            continue

        if prev_dt is not None and curr_dt < prev_dt:
            chrono_violations.append(
                f"Cycle {r.cycle_id} ({r.timestamp_utc}) precedes previous cycle ({prev_dt.isoformat()})"
            )
        prev_dt = curr_dt

    report["duplicate_cycle_ids"] = dup_ids
    report["chronological_violations"] = chrono_violations

    if dup_ids:
        report["verdict_reasons"].append(f"Detected {len(dup_ids)} duplicate cycle ID(s)")
    if chrono_violations:
        report["verdict_reasons"].append(f"Detected {len(chrono_violations)} chronological order violation(s)")

    # 2. Configured Cadence and Gaps
    effective_cadence = (
        expected_cadence
        if expected_cadence is not None
        else records[0].configured_cadence_seconds
    )
    gap_threshold = max(effective_cadence * max_gap_multiplier, max_gap_seconds_floor)

    cadence_gaps: list[dict[str, Any]] = []
    total_gap_seconds = 0.0

    for i in range(1, len(records)):
        t_prev = datetime.fromisoformat(records[i - 1].timestamp_utc)
        t_curr = datetime.fromisoformat(records[i].timestamp_utc)
        delta_sec = (t_curr - t_prev).total_seconds()

        if delta_sec > gap_threshold:
            cadence_gaps.append({
                "from_cycle": records[i - 1].cycle_id,
                "to_cycle": records[i].cycle_id,
                "gap_seconds": round(delta_sec, 2),
                "threshold_seconds": round(gap_threshold, 2),
                "timestamp_from": records[i - 1].timestamp_ist,
                "timestamp_to": records[i].timestamp_ist,
            })
            total_gap_seconds += delta_sec

    report["cadence_analysis"] = {
        "expected_cadence_seconds": effective_cadence,
        "gap_threshold_seconds": gap_threshold,
        "gaps_count": len(cadence_gaps),
        "total_gap_seconds": round(total_gap_seconds, 2),
        "cadence_gaps": cadence_gaps[:20],  # truncate display to first 20
    }

    if cadence_gaps:
        report["verdict_reasons"].append(
            f"Detected {len(cadence_gaps)} cadence gap(s) exceeding {gap_threshold:.1f}s threshold"
        )

    # 3. Session Window Coverage (09:15 to 15:30 IST)
    first_dt_ist = datetime.fromisoformat(records[0].timestamp_ist)
    last_dt_ist = datetime.fromisoformat(records[-1].timestamp_ist)
    first_time = first_dt_ist.time()
    last_time = last_dt_ist.time()

    started_at_open = first_time <= time(9, 15, 30)
    ended_at_close = last_time >= time(15, 30, 0)
    session_covered = started_at_open and ended_at_close

    report["session_coverage"] = {
        "first_cycle_ist": records[0].timestamp_ist,
        "last_cycle_ist": records[-1].timestamp_ist,
        "started_at_open": started_at_open,
        "ended_at_close": ended_at_close,
        "full_session_covered": session_covered,
    }

    # 4. Configured Universe Coverage
    target_universe = expected_universe or DEFAULT_UNIVERSE
    missing_universe_cycles: list[dict[str, Any]] = []

    for r in records:
        missing_symbols = [s for s in target_universe if s not in r.universe_coverage]
        if missing_symbols:
            missing_universe_cycles.append({
                "cycle_id": r.cycle_id,
                "missing_symbols": missing_symbols,
            })

    report["universe_coverage"] = {
        "target_universe": list(target_universe),
        "missing_universe_cycles_count": len(missing_universe_cycles),
        "sample_missing": missing_universe_cycles[:5],
    }

    if missing_universe_cycles:
        report["verdict_reasons"].append(
            f"{len(missing_universe_cycles)} cycle(s) missed required universe symbols"
        )

    # 5. Gate & Signal Consistency (WAIT must have null levels; 11 hard gates)
    gate_violations: list[dict[str, Any]] = []
    error_counts: dict[str, int] = {}

    for r in records:
        if r.error_classification:
            error_counts[r.error_classification] = error_counts.get(r.error_classification, 0) + 1

        sig = r.final_signal
        if sig.get("signal") == "WAIT":
            if (
                sig.get("entry") is not None
                or sig.get("stop_loss") is not None
                or sig.get("target") is not None
                or sig.get("risk_reward") is not None
            ):
                gate_violations.append({
                    "cycle_id": r.cycle_id,
                    "issue": "WAIT signal has non-null trade levels",
                    "signal": sig,
                })

        for g in V1_CANONICAL_11_GATES:
            if g not in r.canonical_gates:
                gate_violations.append({
                    "cycle_id": r.cycle_id,
                    "issue": f"Missing canonical hard gate: {g}",
                })

    report["gate_consistency_violations"] = gate_violations
    report["error_summary"] = error_counts

    if gate_violations:
        report["verdict_reasons"].append(
            f"Detected {len(gate_violations)} gate/signal consistency violation(s)"
        )

    # Determine Verdict
    has_hard_failures = bool(
        malformed_lines
        or dup_ids
        or chrono_violations
        or gate_violations
        or missing_universe_cycles
    )

    if has_hard_failures:
        report["verdict"] = "FAIL"
    elif require_full_session and not session_covered:
        report["verdict"] = "PARTIAL"
        report["verdict_reasons"].append(
            f"Session coverage incomplete: started {first_time} (needed <= 09:15), ended {last_time} (needed >= 15:30)"
        )
    elif cadence_gaps and len(cadence_gaps) > 5:
        report["verdict"] = "PARTIAL"
    else:
        report["verdict"] = "PASS"

    return report


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate shadow evaluation cycles journal.")
    parser.add_argument("path", type=Path, help="Path to cycles.jsonl or session directory")
    parser.add_argument("--cadence", type=float, default=None, help="Expected polling interval in seconds")
    parser.add_argument("--allow-partial-session", action="store_true", help="Allow partial session coverage")
    parser.add_argument("--json", action="store_true", help="Output raw JSON report")
    args = parser.parse_args()

    target = args.path
    if target.is_dir():
        target = target / "cycles.jsonl"

    if not target.exists():
        print(f"ERROR: Cycles journal does not exist: {target}", file=sys.stderr)
        return 1

    report = validate_shadow_cycles(
        target,
        expected_cadence=args.cadence,
        require_full_session=not args.allow_partial_session,
    )

    if args.json:
        print(json.dumps(report, indent=2))
    else:
        print("========================================================================")
        print("STOCK_BOT V1.11.3 SHADOW CYCLES JOURNAL VALIDATOR")
        print("========================================================================")
        print(f"Journal File    : {report['cycles_path']}")
        print(f"Total Cycles    : {report['total_records']}")
        print(f"Malformed Lines : {report['malformed_lines_count']}")
        print(f"Duplicate IDs   : {len(report['duplicate_cycle_ids'])}")
        print(f"Chrono Order    : {'OK' if not report['chronological_violations'] else 'VIOLATIONS'}")
        print(f"Cadence Gaps    : {report['cadence_analysis'].get('gaps_count', 0)}")
        print(f"Session Window  : {'FULL_COVERAGE' if report['session_coverage'].get('full_session_covered') else 'INCOMPLETE'}")
        print(f"Error Counts    : {report['error_summary']}")
        print("------------------------------------------------------------------------")
        print(f"VERDICT         : {report['verdict']}")
        if report["verdict_reasons"]:
            print("Reasons:")
            for r in report["verdict_reasons"]:
                print(f"  - {r}")
        print("========================================================================")

    if report["verdict"] == "PASS":
        return 0
    elif report["verdict"] == "PARTIAL":
        return 2
    else:
        return 1


if __name__ == "__main__":
    sys.exit(main())
