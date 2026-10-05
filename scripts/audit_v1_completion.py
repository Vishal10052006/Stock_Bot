"""Static V1.1-V1.11 completion audit.

This audit checks implementation surfaces only. V1.10 real-market acceptance still
requires an actual operator-run NSE/Upstox session; V1.11 freeze is guarded by that
evidence and therefore cannot be claimed from static structure alone.
"""
from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

REQUIRED = {
    "v1_signal/contracts.py": "canonical signal",
    "nse_universe/v1_gates.py": "hard gates",
    "nse_universe/final_decision.py": "final ranking",
    "nse_universe/handoff.py": "NSE handoff",
    "trading/live/canonical_live_orchestrator.py": "full live chain",
    "trading/live/multi_stock_runtime.py": "multi-stock 5-minute runtime",
    "monitoring/multi_stock_snapshot.py": "dashboard snapshot",
    "dashboard/server.py": "manual review desk API",
    "dashboard/index.html": "manual review desk UI",
    "journal/manual_review.py": "manual review journal",
    "trading/live/upstox_risk_context.py": "live account observer",
    "scripts/accept_v1_real_market.py": "real-market snapshot validator",
    "docs/V1_PRODUCTION_OPERATING_PROCEDURE.md": "V1 operating procedure",
}

TOKENS = {
    "v1_signal/contracts.py": (
        "class V1Signal",
        "level_reasons",
        "evidence_view",
        "MANUAL_REAL_MONEY_REVIEW",
        "broker_execution=False",
    ),
    "nse_universe/v1_gates.py": (
        "V1_HARD_GATE_NAMES",
        "tradable",
        "research_valid",
        "risk_approved",
        "portfolio_approved",
        "rr_valid",
    ),
    "nse_universe/final_decision.py": (
        "if item.gate_report is None:",
        "FinalRankingWeights",
        "risk_reward",
    ),
    "trading/live/multi_stock_runtime.py": (
        "CandleAggregator(timeframe_minutes=5)",
        "NSEFinalHandoff",
        '"Broker orders       : 0"',
    ),
    "dashboard/server.py": (
        "ManualReviewAction",
        "record_review",
        "record_outcome",
        "localhost",
    ),
    "trading/live/upstox_risk_context.py": (
        "GET-only",
        "UDAPI1221",
        "system_curl_get",
    ),
}


def main() -> int:
    failures = []
    print("=" * 72)
    print("STOCK_BOT V1.1-V1.11 IMPLEMENTATION AUDIT")
    print("=" * 72)
    for rel, purpose in REQUIRED.items():
        path = ROOT / rel
        ok = path.is_file()
        print(f"{'PASS' if ok else 'FAIL':5} {rel:<48} {purpose}")
        if not ok:
            failures.append(f"missing {rel}")

    for rel, tokens in TOKENS.items():
        path = ROOT / rel
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8")
        for token in tokens:
            ok = token in text
            print(f"{'PASS' if ok else 'FAIL':5} {rel}: {token}")
            if not ok:
                failures.append(f"{rel} missing token {token!r}")

    print("-" * 72)
    if failures:
        print(f"RESULT: FAIL — {len(failures)} implementation gaps")
        return 2
    print("RESULT: PASS — implementation surfaces for V1.1-V1.11 are present")
    print("NOTE: V1.10 still requires a real NSE/Upstox acceptance run.")
    print("NOTE: V1.11 freeze must follow successful acceptance evidence.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
