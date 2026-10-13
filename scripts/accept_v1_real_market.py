"""Offline validator for a captured V1 real-market acceptance snapshot.

This script never creates a recommendation and never talks to a broker. It validates
an operator-captured snapshot produced by the real NSE/Upstox manual-review runtime.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from v1_signal.contracts import V1Signal, V1SignalContract


REQUIRED_EVIDENCE = ("research", "technical", "fundamental", "market_sector")
REQUIRED_GATES = (
    "tradable",
    "data_fresh",
    "causal",
    "research_valid",
    "analysis_valid",
    "prediction_valid",
    "strategy_approved",
    "risk_approved",
    "portfolio_approved",
    "entry_sl_target_valid",
    "rr_valid",
)


def validate_snapshot(path: Path) -> list[str]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    failures: list[str] = []

    if payload.get("mode") != "live_market_manual_review":
        failures.append("snapshot mode is not live_market_manual_review")
    execution = payload.get("execution", {})
    if execution.get("broker_orders") != 0:
        failures.append("broker_orders must remain 0")
    if execution.get("automated_execution") is not False:
        failures.append("automated_execution must remain false")

    raw_signal = payload.get("v1_signal")
    if not isinstance(raw_signal, dict):
        failures.append("canonical v1_signal is missing")
        return failures

    try:
        signal = V1SignalContract.from_dict(raw_signal)
    except Exception as exc:
        failures.append(f"canonical V1 signal failed contract validation: {exc}")
        return failures

    if signal.authority != "MANUAL_REAL_MONEY_REVIEW":
        failures.append("V1 authority must remain MANUAL_REAL_MONEY_REVIEW")
    if signal.broker_execution:
        failures.append("V1 broker execution must remain disabled")

    evidence = raw_signal.get("evidence_view", {})
    for group in REQUIRED_EVIDENCE:
        if group not in evidence:
            failures.append(f"missing evidence group: {group}")

    gates = signal.gates
    states = gates.get("states", {}) if isinstance(gates, dict) else {}
    if gates.get("approved") is not True:
        if signal.signal is not V1Signal.WAIT:
            failures.append("non-approved gate report cannot produce BUY/SELL")
    else:
        missing = [name for name in REQUIRED_GATES if states.get(name) is not True]
        if missing:
            failures.append(f"gate report claims approved but gates are not all true: {missing}")
        if signal.signal is V1Signal.WAIT:
            failures.append("approved V1 gates with a Strategy-approved setup should not end in WAIT")

    final = payload.get("views", {}).get("final_candidate", {})
    if signal.signal in {V1Signal.BUY, V1Signal.SELL, V1Signal.SHORT}:
        if final.get("status") != "VALID_SETUP":
            failures.append("actionable V1 signal requires final_candidate status VALID_SETUP")
        selected = final.get("selected") or {}
        if str(selected.get("symbol", "")).upper() != signal.symbol.upper():
            failures.append("canonical signal symbol does not match final selected candidate")
        if set(signal.level_reasons) != {"entry", "stop_loss", "target"}:
            failures.append("actionable V1 signal must include reasons for all three trade levels")

    is_live = payload.get("market", {}).get("is_live", True)
    if is_live and signal.signal is V1Signal.WAIT and any(
        signal.entry is not None or signal.stop_loss is not None or signal.target is not None
        for _ in (0,)
    ):
        failures.append("WAIT signal must not expose actionable trade levels")

    if signal.timestamp > signal.valid_until:
        failures.append("valid_until precedes decision timestamp")

    return failures


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate a captured STOCK_BOT V1 real-market snapshot.")
    parser.add_argument("snapshot", type=Path)
    args = parser.parse_args()

    failures = validate_snapshot(args.snapshot)
    print("=" * 72)
    print("STOCK_BOT V1 REAL-MARKET ACCEPTANCE VALIDATOR")
    print("=" * 72)
    print(f"Snapshot            : {args.snapshot}")
    print("Broker execution    : REQUIRED LOCKED")
    if failures:
        for failure in failures:
            print(f"FAIL  {failure}")
        print(f"RESULT              : FAIL ({len(failures)} checks)")
        return 2
    print("PASS  Snapshot satisfies the V1 recommendation-only acceptance contract")
    print("RESULT              : PASS")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
