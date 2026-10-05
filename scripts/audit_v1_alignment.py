"""Static V1 roadmap alignment diagnostic.

Runs without network access or broker credentials. It checks repository structure
against the uploaded V1 recommendation-only contract and reports blockers that
must be resolved before V1.11 freeze.
"""

from __future__ import annotations

from pathlib import Path
import ast

ROOT = Path(__file__).resolve().parents[1]

REQUIRED_PATHS = {
    "v1_signal/contracts.py": "V1.1 canonical signal",
    "nse_universe/pipeline.py": "whole-NSE discovery",
    "nse_universe/portfolio.py": "U07 portfolio gate",
    "nse_universe/final_decision.py": "final ranking",
    "nse_universe/handoff.py": "whole-NSE to final decision handoff",
    "trading/live/canonical_live_orchestrator.py": "canonical live chain",
    "trading/live/manual_decision.py": "Strategy -> Risk manual decision",
    "trading/live/upstox_risk_context.py": "live account/risk observation",
    "monitoring/multi_stock_snapshot.py": "multi-stock V1 snapshot",
    "dashboard/server.py": "human review dashboard",
    "journal/manual_review.py": "manual review journal",
}

GATE_NAMES = (
    "Tradable",
    "Data Fresh",
    "Causal",
    "Research Valid",
    "Analysis Valid",
    "Prediction Valid",
    "Strategy Approved",
    "Risk Approved",
    "Portfolio Approved",
    "Entry/SL/Target Valid",
    "R:R Valid",
)


def _has_attr(path: Path, attr: str) -> bool:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    return any(
        isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))
        and node.name == attr
        for node in tree.body
    )


def _contains(path: Path, needle: str) -> bool:
    return needle in path.read_text(encoding="utf-8")


def main() -> int:
    failures: list[str] = []
    warnings: list[str] = []

    print("=" * 72)
    print("STOCK_BOT V1 ROADMAP ALIGNMENT DIAGNOSTIC")
    print("=" * 72)
    print("Mode                 : STATIC / NO NETWORK")
    print("Broker execution     : MUST REMAIN LOCKED")
    print()

    print("[STRUCTURE]")
    for rel, purpose in REQUIRED_PATHS.items():
        ok = (ROOT / rel).is_file()
        print(f"{'PASS' if ok else 'FAIL':5} {rel:<48} {purpose}")
        if not ok:
            failures.append(f"missing required V1 component: {rel}")

    signal = ROOT / "v1_signal/contracts.py"
    if signal.exists():
        print()
        print("[CANONICAL SIGNAL]")
        checks = (
            ("V1Signal enum", _contains(signal, 'class V1Signal')),
            ("BUY/SELL/WAIT", all(_contains(signal, token) for token in ('BUY = "BUY"', 'SELL = "SELL"', 'WAIT = "WAIT"'))),
            ("Entry/SL/Target", all(_contains(signal, token) for token in ("entry:", "stop_loss:", "target:"))),
            ("R:R", _contains(signal, "risk_reward:")),
            ("valid_until", _contains(signal, "valid_until:")),
            ("research evidence", _contains(signal, "news_research_evidence")),
            ("technical evidence", _contains(signal, "technical_evidence")),
            ("fundamental evidence", _contains(signal, "fundamental_evidence")),
            ("market/sector evidence", _contains(signal, "market_sector_evidence")),
            ("manual-only authority", _contains(signal, 'MANUAL_REAL_MONEY_REVIEW')),
            ("broker lock", _contains(signal, "broker_execution=False")),
        )
        for name, ok in checks:
            print(f"{'PASS' if ok else 'FAIL':5} {name}")
            if not ok:
                failures.append(f"canonical V1 signal missing: {name}")

    final = ROOT / "nse_universe/final_decision.py"
    if final.exists():
        print()
        print("[FINAL CANDIDATE GATES]")
        gate_tokens = {
            "Strategy Approved": "STRATEGY_NO_TRADE",
            "Prediction Valid": "PREDICTION_EVIDENCE_MISSING",
            "Risk Approved": "RISK_REJECTED",
            "Portfolio Approved": "PORTFOLIO_REJECTED",
            "Research/Analysis evidence": "EVIDENCE_INCOMPLETE",
            "Entry/SL/Target Valid": "ENTRY_INVALID",
            "R:R Valid": "RISK_REWARD_INVALID",
        }
        for name, token in gate_tokens.items():
            ok = _contains(final, token)
            print(f"{'PASS' if ok else 'FAIL':5} {name:<28} token={token}")
            if not ok:
                failures.append(f"final candidate gate absent: {name}")

        gate_contract = ROOT / "nse_universe/v1_gates.py"
        explicit = gate_contract.exists() and all(
            f'"{name}"' in gate_contract.read_text(encoding="utf-8")
            for name in (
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
        )
        print(f"{'PASS' if explicit else 'FAIL':5} explicit V1 gate contract")
        if not explicit:
            failures.append("explicit V1 hard-gate contract is incomplete")

        print()
        print("[REQUIRED V1 HARD-GATE CHAIN]")
        for name in GATE_NAMES:
            print(f"{name:<28} {'PRESENT' if explicit else 'MISSING'}")

    decision_chain = ROOT / "trading/decision_chain.py"
    paper_loop = ROOT / "trading/paper/live_loop.py"
    print()
    print("[LEGACY / NON-V1 PATHS]")
    for rel, path in (("trading/decision_chain.py", decision_chain), ("trading/paper/live_loop.py", paper_loop)):
        legacy = path.exists() and "evaluate_strategy_risk(" in path.read_text(encoding="utf-8")
        print(f"{'INFO' if legacy else 'PASS':5} {rel:<32} legacy risk gate={'YES' if legacy else 'NO'}")
        if legacy:
            warnings.append(f"{rel} contains the legacy RiskDecision gate and must not be used as V1 real-money authority.")

    runtime = ROOT / "trading/live/runtime_cli.py"
    if runtime.exists():
        print()
        print("[RUNTIME]")
        checks = (
            ("whole-NSE review mode", _contains(runtime, 'NSE_REVIEW = "nse-review"')),
            ("portfolio snapshot gate", _contains(runtime, "--portfolio-snapshot")),
            ("manual review mode", _contains(runtime, "run_live_multi_stock_review_mode")),
        )
        for name, ok in checks:
            print(f"{'PASS' if ok else 'FAIL':5} {name}")
            if not ok:
                failures.append(f"runtime support missing: {name}")

    final_engine = ROOT / "nse_universe/final_decision.py"
    print()
    print("[FAIL-CLOSED FINAL RANKING]")
    if final_engine.exists():
        ok = "if item.gate_report is None:" in final_engine.read_text(encoding="utf-8")
        print(f"{'PASS' if ok else 'FAIL':5} Final ranking rejects candidates without explicit V1 hard-gate report")
        if not ok:
            failures.append("final ranking is not fail-closed without V1 hard-gate report")

    multi = ROOT / "trading/live/multi_stock_runtime.py"
    if multi.exists():
        print()
        print("[WHOLE-NSE HANDOFF]")
        checks = (
            ("final handoff wired", _contains(multi, "NSEFinalHandoff(")),
            ("portfolio approvals default false", _contains(multi, "portfolio_approved: dict[str, bool] = {symbol: False")),
            ("5-minute candle pipeline", _contains(multi, "CandleAggregator(timeframe_minutes=5)")),
            ("broker orders zero", _contains(multi, '"Broker orders       : 0"')),
        )
        for name, ok in checks:
            print(f"{'PASS' if ok else 'FAIL':5} {name}")
            if not ok:
                failures.append(f"whole-NSE safety/wiring missing: {name}")

    print()
    print("[KNOWN ALIGNMENT RISKS]")
    print("WARN  FinalCandidateEvaluation provenance still needs full data/model/feature/strategy/risk lineage before V1.11 freeze.")
    print("WARN  Multi-stock V1 acceptance evidence has not yet been observed end-to-end on the current branch.")
    print("WARN  Legacy trading/decision_chain.py and trading/paper/live_loop.py remain validation infrastructure and must not be used as V1 real-money authority.")
    
    print()
    print("[RESULT]")
    for warning in warnings:
        print(f"WARN  {warning}")
    if failures:
        print(f"FAIL  {len(failures)} structural checks failed")
        return 2
    print("PASS  Required V1 structural components exist")
    print(f"WARN  {len(warnings)} roadmap-alignment gaps require engineering action")
    print("=" * 72)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
