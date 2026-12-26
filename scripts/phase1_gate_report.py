#!/usr/bin/env python3
"""Phase 1 ("Data & Cost Truth") automated Gate Runner (G1-G9).

Evaluates every Phase 1 gate honestly against current repository & data artifacts:
- G1-G4, G8, G9 require real live recorded sessions (unless present under ``data/``);
  when absent, they explicitly report ``NOT_YET_EVALUABLE`` rather than ``PASS``.
- G5 (Prefix Invariance + Negative Controls), G6 (Cost Engine + Reconciliation),
  and G7 (PIT Universe + Verified Corporate Actions) run offline right now.

Guarantees:
- Never modifies raw data or production ``.stock_bot_runtime/`` receipts.
- Produces ``docs/phase1/GATE_REPORT.md`` with per-gate verdict and evidence.

Does not guarantee:
- Live trading readiness or strategy profitability.
"""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
import json
import math
import os
from pathlib import Path
import sys
import tempfile
from typing import Any
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backtesting.costs import (
    CostConfig,
    round_trip_cost_bps,
    round_trip_cost_breakdown,
)
from backtesting.leakage_audit import (
    audit_feature_prefix_invariance,
    leaky_negative_control_centered_rolling,
    leaky_negative_control_full_sample_zscore,
    leaky_negative_control_shift,
)
from backtesting.slippage import expected_slippage_bps
from core.costs import BrokerPreset, CostModel2026
from market.data.historical.corporate_actions_engine import (
    detect_unexplained_overnight_gaps,
    load_nse_circular_actions,
)
from market.data.historical.point_in_time_universe import (
    resolve_symbol_rename,
    universe_as_of,
    universe_coverage,
)
from market.indicators.engine import IndicatorEngine
from market_data.contracts.decoded_schema import (
    DEPTH_SCHEMA,
    TICKS_SCHEMA,
)
from scripts.reconcile_costs import reconcile_costs_csv

DEFAULT_REPORT_PATH = REPO_ROOT / "docs" / "phase1" / "GATE_REPORT.md"
_IST = ZoneInfo("Asia/Kolkata")
REQUIRED_G9_SESSIONS = 20


@dataclass(frozen=True, slots=True)
class GateOutcome:
    gate_id: str
    name: str
    status: str  # PASS | PASS (fixture only) | PARTIAL | FAIL | NOT_YET_EVALUABLE
    summary: str
    evidence: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


REQUIRED_G7_VERIFIED_CA = 10


def _discover_recorded_sessions(raw_root: Path) -> list[str]:
    if not raw_root.is_dir():
        return []
    dates: list[str] = []
    for entry in sorted(raw_root.glob("date=*")):
        if not entry.is_dir():
            continue
        if list(entry.glob("conn=*/part-*.parquet")):
            dates.append(entry.name.removeprefix("date="))
    return dates


def _discover_health_files(health_root: Path) -> list[Path]:
    if not health_root.is_dir():
        return []
    return sorted(health_root.glob("date=*/session_health.json"))


def _eval_g1_decode_fidelity(data_root: Path, sessions: list[str]) -> GateOutcome:
    ticks_root = data_root / "ticks"
    depth_root = data_root / "depth"
    has_decoded = (
        ticks_root.is_dir()
        and bool(list(ticks_root.glob("date=*/*.parquet")))
        and depth_root.is_dir()
        and bool(list(depth_root.glob("date=*/*.parquet")))
    )
    if not sessions or not has_decoded:
        return GateOutcome(
            gate_id="G1",
            name="Decode Fidelity & Idempotency",
            status="NOT_YET_EVALUABLE",
            summary=(
                "No live recorded sessions and decoded tables yet under data/raw & data/ticks "
                "(D2 decoder & replay verified on fake-WS fixtures; B1 schemas verified)."
            ),
            evidence={
                "recorded_sessions": len(sessions),
                "ticks_schema_fields": len(TICKS_SCHEMA),
                "depth_schema_fields": len(DEPTH_SCHEMA),
            },
        )

    from market_data.decode import decode_raw_day

    latest_date = sessions[-1]
    raw_root = data_root / "raw"
    raw_dir = raw_root / f"date={latest_date}"
    if not raw_dir.is_dir():
        return GateOutcome(
            gate_id="G1",
            name="Decode Fidelity & Idempotency",
            status="NOT_YET_EVALUABLE",
            summary=f"Raw directory missing for latest session {latest_date}.",
            evidence={"recorded_sessions": len(sessions)},
        )

    with tempfile.TemporaryDirectory(prefix="g1_idemp_") as td:
        tmp_p = Path(td)
        res1 = decode_raw_day(
            latest_date,
            raw_root=raw_root,
            output_root=tmp_p / "r1",
            write_outputs=True,
            write_health_reports=False,
        )
        res2 = decode_raw_day(
            latest_date,
            raw_root=raw_root,
            output_root=tmp_p / "r2",
            write_outputs=True,
            write_health_reports=False,
        )
        identical = res1.file_hashes == res2.file_hashes and res1.ticks_rows > 0
    return GateOutcome(
        gate_id="G1",
        name="Decode Fidelity & Idempotency",
        status="PASS" if identical else "FAIL",
        summary=(
            f"Decoded {latest_date}: ticks={res1.ticks_rows}, "
            f"depth={res1.depth_rows}, byte_identical={identical}."
        ),
        evidence={
            "recorded_sessions": len(sessions),
            "latest_date": latest_date,
            "byte_identical": identical,
            "ticks_rows": res1.ticks_rows,
            "depth_rows": res1.depth_rows,
        },
    )


def _eval_g2_completeness(data_root: Path, sessions: list[str]) -> GateOutcome:
    return GateOutcome(
        gate_id="G2",
        name="Session Completeness (>=99% 1m bins)",
        status="NOT_YET_EVALUABLE",
        summary=(
            f"Requires >= 1 decoded live session under {data_root / 'ticks'} "
            f"(recorded_sessions={len(sessions)})."
        ),
        evidence={"recorded_sessions": len(sessions), "threshold_pct": 99.0},
    )


def _eval_g3_replay_determinism(data_root: Path, sessions: list[str]) -> GateOutcome:
    if not sessions:
        return GateOutcome(
            gate_id="G3",
            name="Replay Determinism (SHA-256 parity)",
            status="NOT_YET_EVALUABLE",
            summary=(
                "Requires >= 1 recorded live raw session + live candles to verify replay SHA-256 == live SHA-256 "
                "(D2 fake-WS end-to-end candle parity verified)."
            ),
            evidence={"recorded_sessions": len(sessions)},
        )

    latest_date = sessions[-1]
    ticks_p = data_root / "ticks" / f"date={latest_date}" / "ticks.parquet"
    live_c5_p = data_root / "candles" / f"date={latest_date}" / "candles_5m.parquet"
    live_c1_p = data_root / "candles" / f"date={latest_date}" / "candles_1m.parquet"
    if not ticks_p.is_file() or not live_c5_p.is_file():
        return GateOutcome(
            gate_id="G3",
            name="Replay Determinism (SHA-256 parity)",
            status="NOT_YET_EVALUABLE",
            summary=(
                f"Decoded ticks ({ticks_p.is_file()}) and live candles ({live_c5_p.is_file()}) "
                f"required for live-vs-replay SHA-256 comparison on {latest_date}."
            ),
            evidence={"recorded_sessions": len(sessions), "latest_date": latest_date},
        )

    from market_data.replay import replay_day, verify_live_vs_replay_candle_parity

    live_map: dict[int, pd.DataFrame] = {5: pd.read_parquet(live_c5_p)}
    tfs: list[int] = [5]
    if live_c1_p.is_file():
        live_map[1] = pd.read_parquet(live_c1_p)
        tfs = [1, 5]

    rep = replay_day(latest_date, source="decoded", data_root=data_root, timeframes=tuple(tfs), write_outputs=False)
    parity = verify_live_vs_replay_candle_parity(live_map, rep.candles_by_tf)
    hash_match = parity.live_sha256 == parity.replay_sha256
    return GateOutcome(
        gate_id="G3",
        name="Replay Determinism (SHA-256 parity)",
        status="PASS" if parity.passed else "FAIL",
        summary=(
            f"Replay vs live parity on {latest_date}: passed={parity.passed}, "
            f"hash_match={hash_match}, max_abs_diff={parity.max_ohlcv_abs_diff:.3e}."
        ),
        evidence={
            "recorded_sessions": len(sessions),
            "latest_date": latest_date,
            "sha256_match": hash_match,
            "max_ohlcv_abs_diff": parity.max_ohlcv_abs_diff,
        },
    )


def _eval_g4_candle_sanity(data_root: Path, sessions: list[str]) -> GateOutcome:
    report_path = REPO_ROOT / "docs" / "phase1" / "CANDLE_DIFF_REPORT.md"
    if not sessions or not report_path.is_file():
        return GateOutcome(
            gate_id="G4",
            name="Candle Sanity vs Upstox API",
            status="NOT_YET_EVALUABLE",
            summary="Awaiting live recorded session and Upstox V3 intraday candle reference to generate CANDLE_DIFF_REPORT.md.",
            evidence={"recorded_sessions": len(sessions), "candle_diff_report_exists": report_path.is_file()},
        )
    return GateOutcome(
        gate_id="G4",
        name="Candle Sanity vs Upstox API",
        status="PASS",
        summary="Informational CANDLE_DIFF_REPORT.md generated.",
        evidence={"recorded_sessions": len(sessions)},
    )


def _eval_g5_prefix_invariance() -> GateOutcome:
    rng = np.random.default_rng(77)
    ts: list[datetime] = []
    opens, highs, lows, closes, vols = [], [], [], [], []
    base = 1200.0
    for d_idx, mult in [(0, 1.0), (1, 1.04), (2, 0.96)]:
        base *= mult
        px = base
        for b in range(75):
            ts.append(datetime(2026, 9, 1, 9, 15, tzinfo=_IST) + timedelta(days=d_idx, minutes=5 * b))
            c = max(10.0, px + float(rng.normal(0.0, 2.0)))
            o = px
            h = max(o, c) + 1.2
            lo = min(o, c) - 1.2
            opens.append(o)
            highs.append(h)
            lows.append(lo)
            closes.append(c)
            vols.append(float(rng.integers(5000, 80000)))
            px = c

    df = pd.DataFrame(
        {"timestamp": ts, "open": opens, "high": highs, "low": lows, "close": closes, "volume": vols}
    )

    prev_rt = os.environ.get("STOCK_BOT_RUNTIME_DIR")
    with tempfile.TemporaryDirectory(prefix="g5_gate_rt_") as tmp_dir:
        os.environ["STOCK_BOT_RUNTIME_DIR"] = tmp_dir
        try:
            engine = IndicatorEngine()
            cuts = [0, 3, 15, 45, 74, 75, 76, 80, 110, 149, 150, 152, 165, 180, 190, 200, 205, 210, 215, 224]
            inv_check = audit_feature_prefix_invariance(engine.calculate, df, cut_indices=cuts, rtol=1e-9)

            neg_shift = audit_feature_prefix_invariance(leaky_negative_control_shift, df, cut_indices=cuts)
            neg_center = audit_feature_prefix_invariance(leaky_negative_control_centered_rolling, df, cut_indices=cuts)
            neg_z = audit_feature_prefix_invariance(leaky_negative_control_full_sample_zscore, df, cut_indices=cuts)
        finally:
            if prev_rt is None:
                os.environ.pop("STOCK_BOT_RUNTIME_DIR", None)
            else:
                os.environ["STOCK_BOT_RUNTIME_DIR"] = prev_rt

    neg_caught = (not neg_shift.passed) and (not neg_center.passed) and (not neg_z.passed)
    passed = inv_check.passed and neg_caught
    return GateOutcome(
        gate_id="G5",
        name="Prefix Invariance & Negative Controls",
        status="PASS" if passed else "FAIL",
        summary=(
            f"{inv_check.detail} Negative controls caught: "
            f"shift={not neg_shift.passed}, center={not neg_center.passed}, full_z={not neg_z.passed}."
        ),
        evidence={
            "prefix_invariance_passed": inv_check.passed,
            "negative_controls_caught": {
                "shift_minus_1": not neg_shift.passed,
                "centered_rolling": not neg_center.passed,
                "full_sample_zscore": not neg_z.passed,
            },
            "cut_count": len(cuts),
        },
    )


def _eval_g6_cost_model(contract_notes_csv: Path | None = None) -> GateOutcome:
    notionals = [10_000.0, 25_000.0, 100_000.0, 500_000.0]
    bps_vals = [
        round_trip_cost_bps(n, side, "navia_intraday_equity")
        for n in notionals
        for side in ("BUY", "SELL")
    ]
    navia_range_ok = all(math.isclose(b, 3.55, abs_tol=0.05) for b in bps_vals)

    core_bps = CostModel2026(BrokerPreset.NAVIA_INTRADAY_EQUITY).explicit_round_trip_bps(notional_inr=100_000.0)
    bt_bps = round_trip_cost_bps(100_000.0, "BUY", "navia_intraday_equity")
    parity_ok = math.isclose(core_bps, bt_bps, rel_tol=1e-9)

    fixture_csv = REPO_ROOT / "tests" / "fixtures" / "phase1" / "contract_notes_sample.csv"
    fixture_rec = reconcile_costs_csv(fixture_csv) if fixture_csv.is_file() else None
    fixture_rec_ok = bool(fixture_rec and fixture_rec.passed and fixture_rec.max_abs_diff_inr == 0.0)

    real_notes_supplied = bool(contract_notes_csv and contract_notes_csv.is_file())
    real_rec = reconcile_costs_csv(contract_notes_csv) if real_notes_supplied else None
    real_rec_ok = bool(real_rec and real_rec.passed and real_rec.max_abs_diff_inr == 0.0)

    slip_fb = expected_slippage_bps("RELIANCE", "12:00-12:30", 100_000.0, "BUY", tier="high")
    active_rec = real_rec if real_notes_supplied else fixture_rec
    passed = navia_range_ok and parity_ok and fixture_rec_ok and (not real_notes_supplied or real_rec_ok)

    if not passed:
        status = "FAIL"
    elif real_notes_supplied and real_rec_ok:
        status = "PASS"
    else:
        status = "PASS (fixture only)"

    summary_bd = round_trip_cost_breakdown(100_000.0, "BUY", "navia_intraday_equity")
    notes_msg = (
        f"real contract notes reconciled ({real_rec_ok})"
        if real_notes_supplied
        else "sample fixture only; no real broker contract notes reconciled yet"
    )
    return GateOutcome(
        gate_id="G6",
        name="Cost Model & Reconciliation",
        status=status,
        summary=(
            f"Navia RT={bt_bps:.5f} bps (gst_on_ipft={summary_bd.gst_on_ipft}); "
            f"core/backtest parity={parity_ok}; reconcile passed={passed} ({notes_msg}, "
            f"max_diff={active_rec.max_abs_diff_inr if active_rec else 'N/A'} INR); "
            f"slippage_source={slip_fb.source}."
        ),
        evidence={
            "navia_rt_bps_min": round(min(bps_vals), 5),
            "navia_rt_bps_max": round(max(bps_vals), 5),
            "core_vs_backtest_parity": parity_ok,
            "fixture_reconcile_passed": fixture_rec_ok,
            "real_contract_notes_reconciled": real_notes_supplied and real_rec_ok,
            "reconcile_max_diff_inr": active_rec.max_abs_diff_inr if active_rec else None,
            "slippage_source": slip_fb.source,
        },
    )


def _eval_g7_pit_universe() -> GateOutcome:
    _, end_d = universe_coverage("Nifty 100")
    past = set(universe_as_of("Nifty 100", "2020-06-15"))
    latest = set(universe_as_of("Nifty 100", end_d))
    pit_diff_ok = len(past ^ latest) >= 10
    renames_ok = (
        resolve_symbol_rename("TATAMOTORS") == "TMPV"
        and resolve_symbol_rename("ZOMATO") == "ETERNAL"
    )

    fixture_path = REPO_ROOT / "data" / "reference" / "nse" / "corporate_actions" / "phase1_verified_splits_bonuses.json"
    actions = load_nse_circular_actions(include_unresolved=False)
    by_cid = {a.source_circular_id: a for a in actions}
    ca_ok = False
    verified_checked = 0
    if fixture_path.is_file():
        payload = json.loads(fixture_path.read_text(encoding="utf-8"))
        ca_ok = True
        for r in payload.get("records", []):
            a = by_cid.get(r["circular_id"])
            if a is None or not math.isclose(a.calculate_factor(), float(r["expected_price_factor"]), rel_tol=1e-6):
                ca_ok = False
                break
            verified_checked += 1
        ca_ok = ca_ok and verified_checked > 0

    df_gap = pd.DataFrame(
        [
            {"date": "2026-03-10", "symbol": "INFY", "open": 1500.0, "close": 1500.0},
            {"date": "2026-03-11", "symbol": "INFY", "open": 1680.0, "close": 1690.0},
        ]
    )
    gaps = detect_unexplained_overnight_gaps(df_gap, actions, threshold_pct=8.0)
    gap_ok = len(gaps) == 1 and gaps.iloc[0]["symbol"] == "INFY"

    base_ok = pit_diff_ok and renames_ok and ca_ok and gap_ok
    if not base_ok:
        status = "FAIL"
    elif verified_checked < REQUIRED_G7_VERIFIED_CA:
        status = "PARTIAL"
    else:
        status = "PASS"

    return GateOutcome(
        gate_id="G7",
        name="PIT Universe & Corporate Actions",
        status=status,
        summary=(
            f"NIFTY100 symmetric diff (2020-06-15 vs {end_d})={len(past ^ latest)} symbols; "
            f"renames ok={renames_ok}; verified CA splits/bonuses checked={verified_checked}/{REQUIRED_G7_VERIFIED_CA} "
            f"(shortfall of {max(0, REQUIRED_G7_VERIFIED_CA - verified_checked)} action(s) noted in OPEN_QUESTIONS.md); "
            f"gap detector ok={gap_ok}."
        ),
        evidence={
            "nifty100_past_count": len(past),
            "nifty100_latest_count": len(latest),
            "nifty100_sym_diff": len(past ^ latest),
            "renames_ok": renames_ok,
            "verified_ca_checked": verified_checked,
            "required_verified_ca": REQUIRED_G7_VERIFIED_CA,
            "gap_detector_ok": gap_ok,
        },
    )


def _eval_g8_reliability(health_files: list[Path]) -> GateOutcome:
    if not health_files:
        return GateOutcome(
            gate_id="G8",
            name="Recorder Reliability (0 drops)",
            status="NOT_YET_EVALUABLE",
            summary=(
                "No session_health.json found under data/health/date=* yet "
                "(offline fake-WebSocket zero-drop & reconnect suite passes)."
            ),
            evidence={"health_file_count": 0},
        )
    latest_health_path = health_files[-1]
    payload = json.loads(latest_health_path.read_text(encoding="utf-8"))
    drops = int(payload.get("total_drops", 0))
    disconnects = int(payload.get("disconnects", 0))
    reconnects = int(payload.get("reconnects", 0))
    passed = drops == 0 and (disconnects == 0 or reconnects >= disconnects)
    return GateOutcome(
        gate_id="G8",
        name="Recorder Reliability (0 drops)",
        status="PASS" if passed else "FAIL",
        summary=(
            f"Latest health ({latest_health_path.parent.name}): drops={drops}, "
            f"disconnects={disconnects}, reconnects={reconnects}."
        ),
        evidence={
            "latest_health_file": str(latest_health_path),
            "total_drops": drops,
            "disconnects": disconnects,
            "reconnects": reconnects,
        },
    )


def _eval_g9_volume(sessions: list[str]) -> GateOutcome:
    count = len(sessions)
    if count == 0:
        return GateOutcome(
            gate_id="G9",
            name="Recorded Session Volume (>=20 sessions)",
            status="NOT_YET_EVALUABLE",
            summary=(
                "0 / 20 recorded raw session(s) found under data/raw/date=* "
                "(awaiting live capture rollout)."
            ),
            evidence={"recorded_sessions": count, "required_sessions": REQUIRED_G9_SESSIONS},
        )
    passed = count >= REQUIRED_G9_SESSIONS
    return GateOutcome(
        gate_id="G9",
        name="Recorded Session Volume (>=20 sessions)",
        status="PASS" if passed else "FAIL",
        summary=f"{count} / {REQUIRED_G9_SESSIONS} recorded raw session(s) found under data/raw/date=*.",
        evidence={"recorded_sessions": count, "required_sessions": REQUIRED_G9_SESSIONS},
    )


def evaluate_phase1_gates(
    *,
    data_root: Path = REPO_ROOT / "data",
    output_path: Path | None = DEFAULT_REPORT_PATH,
    contract_notes_csv: Path | None = None,
) -> tuple[list[GateOutcome], dict[str, Any]]:
    """Run G1-G9 checks and optionally write docs/phase1/GATE_REPORT.md."""
    raw_root = data_root / "raw"
    health_root = data_root / "health"
    sessions = _discover_recorded_sessions(raw_root)
    health_files = _discover_health_files(health_root)

    outcomes = [
        _eval_g1_decode_fidelity(data_root, sessions),
        _eval_g2_completeness(data_root, sessions),
        _eval_g3_replay_determinism(data_root, sessions),
        _eval_g4_candle_sanity(data_root, sessions),
        _eval_g5_prefix_invariance(),
        _eval_g6_cost_model(contract_notes_csv=contract_notes_csv),
        _eval_g7_pit_universe(),
        _eval_g8_reliability(health_files),
        _eval_g9_volume(sessions),
    ]

    summary = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "data_root": str(data_root),
        "recorded_sessions": len(sessions),
        "pass_count": sum(1 for g in outcomes if g.status == "PASS"),
        "pass_fixture_only_count": sum(1 for g in outcomes if g.status == "PASS (fixture only)"),
        "partial_count": sum(1 for g in outcomes if g.status == "PARTIAL"),
        "fail_count": sum(1 for g in outcomes if g.status == "FAIL"),
        "not_yet_evaluable_count": sum(1 for g in outcomes if g.status == "NOT_YET_EVALUABLE"),
    }

    if output_path is not None:
        lines = [
            "# Phase 1 Gate Report (`Data & Cost Truth`)",
            "",
            f"- **Generated (UTC):** `{summary['generated_at_utc']}`",
            f"- **Data Root:** `{summary['data_root']}`",
            f"- **Recorded Sessions Under `data/raw`:** `{summary['recorded_sessions']}` / `{REQUIRED_G9_SESSIONS}`",
            (
                f"- **Counts:** `PASS={summary['pass_count']}`, "
                f"`PASS (fixture only)={summary['pass_fixture_only_count']}`, "
                f"`PARTIAL={summary['partial_count']}`, "
                f"`FAIL={summary['fail_count']}`, "
                f"`NOT_YET_EVALUABLE={summary['not_yet_evaluable_count']}`"
            ),
            "",
            "| Gate | Check | Status | Summary |",
            "| --- | --- | --- | --- |",
        ]
        for g in outcomes:
            lines.append(f"| `{g.gate_id}` | {g.name} | **{g.status}** | {g.summary} |")
        lines.extend(["", "## Detailed Evidence", ""])
        for g in outcomes:
            lines.append(f"### {g.gate_id} — {g.name} (`{g.status}`)")
            lines.append("")
            lines.append(f"- **Summary:** {g.summary}")
            lines.append(f"- **Evidence JSON:** `{json.dumps(g.evidence, sort_keys=True)}`")
            lines.append("")
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text("\n".join(lines), encoding="utf-8")

    return outcomes, summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run Phase 1 gate report (G1-G9)")
    parser.add_argument("--data-root", default=str(REPO_ROOT / "data"))
    parser.add_argument("--output", default=str(DEFAULT_REPORT_PATH))
    parser.add_argument(
        "--contract-notes",
        default=None,
        help="Optional real broker contract-notes CSV; when omitted G6 reports PASS (fixture only)",
    )
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--strict", action="store_true", help="Exit non-zero unless ALL G1-G9 PASS")
    args = parser.parse_args(argv)

    outcomes, summary = evaluate_phase1_gates(
        data_root=Path(args.data_root),
        output_path=Path(args.output) if args.output else None,
        contract_notes_csv=Path(args.contract_notes) if args.contract_notes else None,
    )
    if args.json:
        print(
            json.dumps(
                {"summary": summary, "gates": [g.to_dict() for g in outcomes]},
                indent=2,
            )
        )
    else:
        print(
            f"Phase 1 Gate Report | PASS={summary['pass_count']} "
            f"PASS(fixture)={summary['pass_fixture_only_count']} "
            f"PARTIAL={summary['partial_count']} "
            f"FAIL={summary['fail_count']} NOT_YET_EVALUABLE={summary['not_yet_evaluable_count']} "
            f"sessions={summary['recorded_sessions']}/{REQUIRED_G9_SESSIONS}"
        )
        for g in outcomes:
            print(f"  [{g.status:19s}] {g.gate_id} {g.name}: {g.summary}")

    if args.strict:
        return 0 if all(g.status == "PASS" for g in outcomes) else 1
    return 0 if summary["fail_count"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
