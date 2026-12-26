#!/usr/bin/env python3
"""Reconcile modelled transaction charges against broker contract-note CSVs.

Guarantees:
- Compares every trade leg component-by-component (brokerage, stt,
  exchange_txn, ipft, sebi, stamp_duty, gst, total) under ``broker_rounding``.
- Reports exact differences in INR (actual - model) and flags any component
  mismatch exceeding half a paisa (0.005 INR).
- Exits non-zero if any unexplained discrepancy exists.

Does not guarantee:
- Contract-note PDF parsing; requires normalized CSV input matching the
  contract-note reconciliation schema.
"""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
import json
from pathlib import Path
import sys
from typing import Any

import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from backtesting.costs import CostConfig, TransactionCostModel

_PAISA_TOLERANCE = 0.005
_COMPONENTS: tuple[tuple[str, str], ...] = (
    ("brokerage", "actual_brokerage"),
    ("stt", "actual_stt"),
    ("exchange_transaction", "actual_exchange_txn"),
    ("ipft", "actual_ipft"),
    ("sebi", "actual_sebi"),
    ("stamp_duty", "actual_stamp_duty"),
    ("gst", "actual_gst"),
    ("total", "actual_total"),
)


@dataclass(frozen=True, slots=True)
class ReconciliationReport:
    """Audit output of comparing broker CSV rows to modelled charges."""

    trade_count: int
    profile: str
    rounding_mode: str
    gst_on_ipft: bool
    passed: bool
    max_abs_diff_inr: float
    component_totals_actual: dict[str, float]
    component_totals_model: dict[str, float]
    component_diffs_inr: dict[str, float]
    flagged_mismatches: tuple[dict[str, Any], ...]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def reconcile_costs_csv(
    csv_path: str | Path,
    *,
    profile: str = "navia_intraday_equity",
    rounding_mode: str = "broker_rounding",
    gst_on_ipft: bool | None = None,
    stt_nearest_rupee: bool = False,
) -> ReconciliationReport:
    """Reconcile contract-note trade rows from CSV against the unified schedule."""
    df = pd.read_csv(csv_path)
    required = {
        "trade_id",
        "trade_date",
        "symbol",
        "side",
        "quantity",
        "price",
        *{actual_col for _, actual_col in _COMPONENTS},
    }
    missing = required - set(df.columns)
    if missing:
        raise ValueError(f"Reconciliation CSV missing required columns: {sorted(missing)}")

    comp_actual = {comp: 0.0 for comp, _ in _COMPONENTS}
    comp_model = {comp: 0.0 for comp, _ in _COMPONENTS}
    mismatches: list[dict[str, Any]] = []
    max_abs_diff = 0.0
    effective_gst_on_ipft = False

    for row in df.itertuples(index=False):
        cfg = CostConfig.for_profile(
            profile,
            as_of_date=str(row.trade_date),
            rounding_mode=rounding_mode,
            gst_on_ipft=gst_on_ipft,
            stt_nearest_rupee=stt_nearest_rupee,
        )
        effective_gst_on_ipft = cfg.gst_on_ipft
        bd = TransactionCostModel(cfg).calculate(
            price=float(row.price),
            quantity=float(row.quantity),
            side=str(row.side),
        )
        model_dict = bd.to_dict()
        for comp, actual_col in _COMPONENTS:
            act_val = float(getattr(row, actual_col))
            mod_val = float(model_dict[comp])
            comp_actual[comp] += act_val
            comp_model[comp] += mod_val
            diff = round(act_val - mod_val, 4)
            max_abs_diff = max(max_abs_diff, abs(diff))
            if abs(diff) > _PAISA_TOLERANCE:
                mismatches.append(
                    {
                        "trade_id": str(row.trade_id),
                        "trade_date": str(row.trade_date),
                        "symbol": str(row.symbol),
                        "side": str(row.side),
                        "component": comp,
                        "actual_inr": round(act_val, 4),
                        "model_inr": round(mod_val, 4),
                        "diff_inr": diff,
                    }
                )

    comp_diffs = {
        comp: round(comp_actual[comp] - comp_model[comp], 4)
        for comp, _ in _COMPONENTS
    }
    return ReconciliationReport(
        trade_count=len(df),
        profile=profile,
        rounding_mode=rounding_mode,
        gst_on_ipft=effective_gst_on_ipft,
        passed=(len(mismatches) == 0),
        max_abs_diff_inr=round(max_abs_diff, 4),
        component_totals_actual={k: round(v, 4) for k, v in comp_actual.items()},
        component_totals_model={k: round(v, 4) for k, v in comp_model.items()},
        component_diffs_inr=comp_diffs,
        flagged_mismatches=tuple(mismatches),
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Reconcile broker contract notes vs unified cost schedule")
    parser.add_argument(
        "--csv",
        default=str(REPO_ROOT / "tests" / "fixtures" / "phase1" / "contract_notes_sample.csv"),
        help="Path to contract-note trades CSV",
    )
    parser.add_argument("--profile", default="navia_intraday_equity")
    parser.add_argument("--rounding-mode", default="broker_rounding", choices=["broker_rounding", "no_rounding"])
    parser.add_argument("--gst-on-ipft", action="store_true", default=False)
    parser.add_argument("--stt-nearest-rupee", "--round-stt-to-rupee", dest="stt_nearest_rupee", action="store_true", default=False)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    rep = reconcile_costs_csv(
        args.csv,
        profile=args.profile,
        rounding_mode=args.rounding_mode,
        gst_on_ipft=args.gst_on_ipft if args.gst_on_ipft else None,
        stt_nearest_rupee=args.stt_nearest_rupee,
    )
    if args.json:
        print(json.dumps(rep.to_dict(), indent=2))
    else:
        status = "PASS" if rep.passed else "FAIL"
        print(f"Cost Reconciliation [{status}] trades={rep.trade_count} profile={rep.profile} max_abs_diff={rep.max_abs_diff_inr:.4f} INR")
        for comp, diff in rep.component_diffs_inr.items():
            print(f"  {comp:22s}: actual={rep.component_totals_actual[comp]:9.2f}  model={rep.component_totals_model[comp]:9.2f}  diff={diff:+.4f}")
        if rep.flagged_mismatches:
            print("Flagged mismatches:")
            for m in rep.flagged_mismatches:
                print(f"  {m}")
    return 0 if rep.passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
