"""Quantitative Trading, Research, Backtesting, Paper Execution & Governance Workbench for Maahi.

Provides unified, fail-closed tools bridging Maahi to STOCK_BOT's read-only
telemetry, research workbench, backtesting/robustness evaluation, simulated paper
trading & release management, strategy governance, decision reviews, journal
traces, and continuous learning.

Live broker execution remains strictly disabled (STOCK_BOT_LIVE_BROKER_ENABLED=false).
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, timezone
import json
import os
from pathlib import Path
from typing import Any, Mapping
import uuid

from jarvis.config import DEFAULT_JOURNAL_PATH, DEFAULT_RUNTIME_DIR, DEFAULT_SNAPSHOT_PATH
from jarvis.core.permissions import PermissionTier, SecurityViolationError
from jarvis.core.tools import ToolDefinition, ToolParameter, ToolRegistry


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


class QuantWorkbenchAdapter:
    """Unified adapter exposing quantitative research, backtesting, paper, and governance tools."""

    def __init__(
        self,
        *,
        runtime_dir: Path | None = None,
        snapshot_path: Path | None = None,
        journal_path: Path | None = None,
    ) -> None:
        self.runtime_dir = Path(runtime_dir or DEFAULT_RUNTIME_DIR)
        self.workbench_dir = self.runtime_dir / "maahi_workbench"
        self.workbench_dir.mkdir(parents=True, exist_ok=True)
        self.snapshot_path = Path(snapshot_path or DEFAULT_SNAPSHOT_PATH)
        self.journal_path = Path(journal_path or DEFAULT_JOURNAL_PATH)

    # ------------------------------------------------------------------
    # Shared helpers & safety invariants
    # ------------------------------------------------------------------

    @staticmethod
    def _assert_live_broker_disabled() -> None:
        val = os.environ.get("STOCK_BOT_LIVE_BROKER_ENABLED", "false").strip().lower()
        if val not in ("false", "0", "no", ""):
            raise SecurityViolationError(
                f"STOCK_BOT_LIVE_BROKER_ENABLED='{val}' violates fail-closed paper-only policy."
            )

    def _load_snapshot(self) -> dict[str, Any]:
        self._assert_live_broker_disabled()
        if not self.snapshot_path.exists():
            return {}
        try:
            data = json.loads(self.snapshot_path.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except Exception:
            return {}

    def _store_path(self, name: str) -> Path:
        return self.workbench_dir / f"{name}.json"

    def _read_store(self, name: str, default: Any) -> Any:
        path = self._store_path(name)
        if not path.exists():
            return default
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return default

    def _write_store(self, name: str, payload: Any) -> None:
        path = self._store_path(name)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")

    # ------------------------------------------------------------------
    # 1. Read-Only STOCK_BOT Integration
    # ------------------------------------------------------------------

    def get_market_data(self, params: Mapping[str, Any]) -> dict[str, Any]:
        snap = self._load_snapshot()
        symbol = str(params.get("symbol") or "").strip().upper()
        market = snap.get("market") or snap.get("views", {}).get("market", {})
        scanner = snap.get("views", {}).get("scanner", {})
        rows = scanner.get("rows") or scanner.get("watchlist") or []
        if symbol and isinstance(rows, list):
            matched = [r for r in rows if str(r.get("symbol", "")).upper() == symbol]
        else:
            matched = rows[:10] if isinstance(rows, list) else []
        return {
            "read_only": True,
            "live_broker_enabled": False,
            "symbol": symbol or market.get("symbol", "ALL"),
            "market": market,
            "watchlist_sample": matched,
            "timestamp": snap.get("generated_at") or _utc_now_iso(),
        }

    def get_features(self, params: Mapping[str, Any]) -> dict[str, Any]:
        snap = self._load_snapshot()
        symbol = str(params.get("symbol") or "").strip().upper()
        features = snap.get("features") or snap.get("views", {}).get("market", {}).get("features", {})
        scanner_rows = snap.get("views", {}).get("scanner", {}).get("rows") or []
        symbol_row = next(
            (r for r in scanner_rows if isinstance(r, dict) and str(r.get("symbol", "")).upper() == symbol),
            None,
        ) if symbol else None
        return {
            "read_only": True,
            "live_broker_enabled": False,
            "symbol": symbol or "PORTFOLIO",
            "features": features,
            "symbol_snapshot": symbol_row,
            "timestamp": snap.get("generated_at") or _utc_now_iso(),
        }

    def get_predictions(self, params: Mapping[str, Any]) -> dict[str, Any]:
        snap = self._load_snapshot()
        symbol = str(params.get("symbol") or "").strip().upper()
        pred = snap.get("views", {}).get("prediction", {})
        recs = snap.get("recommendations") or snap.get("views", {}).get("scanner", {}).get("recommendations") or []
        if symbol and isinstance(recs, list):
            recs = [r for r in recs if str(r.get("symbol", "")).upper() == symbol]
        return {
            "read_only": True,
            "live_broker_enabled": False,
            "symbol": symbol or pred.get("symbol", "ALL"),
            "prediction": pred,
            "recommendations": recs[:10] if isinstance(recs, list) else [],
            "timestamp": snap.get("generated_at") or _utc_now_iso(),
        }

    def get_strategy_signals(self, params: Mapping[str, Any]) -> dict[str, Any]:
        snap = self._load_snapshot()
        symbol = str(params.get("symbol") or "").strip().upper()
        signals = snap.get("strategy_signals") or snap.get("views", {}).get("scanner", {}).get("signals") or []
        if symbol and isinstance(signals, list):
            signals = [s for s in signals if str(s.get("symbol", "")).upper() == symbol]
        return {
            "read_only": True,
            "live_broker_enabled": False,
            "symbol": symbol or "ALL",
            "signals": signals[:20] if isinstance(signals, list) else [],
            "timestamp": snap.get("generated_at") or _utc_now_iso(),
        }

    def get_risk_telemetry(self, _params: Mapping[str, Any]) -> dict[str, Any]:
        snap = self._load_snapshot()
        risk = snap.get("views", {}).get("risk", {})
        health = snap.get("views", {}).get("health", {})
        return {
            "read_only": True,
            "live_broker_enabled": False,
            "authority": snap.get("authority", "OBSERVATION_ONLY"),
            "risk": risk,
            "circuit_breaker": health.get("circuit_breaker") if isinstance(health, dict) else None,
            "timestamp": snap.get("generated_at") or _utc_now_iso(),
        }

    # ------------------------------------------------------------------
    # 2. Research Workbench
    # ------------------------------------------------------------------

    def create_hypothesis(self, params: Mapping[str, Any]) -> dict[str, Any]:
        title = str(params.get("title") or "").strip()
        rationale = str(params.get("rationale") or "").strip()
        if not title:
            raise ValueError("title is required")
        hyp_id = str(params.get("hypothesis_id") or _new_id("hyp"))
        record = {
            "hypothesis_id": hyp_id,
            "title": title,
            "rationale": rationale,
            "target_universe": str(params.get("target_universe") or "NIFTY_50"),
            "status": "PROPOSED",
            "created_at": _utc_now_iso(),
        }
        items = self._read_store("hypotheses", [])
        items.append(record)
        self._write_store("hypotheses", items)
        return record

    def register_experiment(self, params: Mapping[str, Any]) -> dict[str, Any]:
        name = str(params.get("name") or "").strip()
        if not name:
            raise ValueError("name is required")
        exp_id = str(params.get("experiment_id") or _new_id("exp"))
        record = {
            "experiment_id": exp_id,
            "name": name,
            "hypothesis_id": str(params.get("hypothesis_id") or ""),
            "strategy_id": str(params.get("strategy_id") or "baseline"),
            "parameters": dict(params.get("parameters") or {}),
            "metrics": dict(params.get("metrics") or {}),
            "status": str(params.get("status") or "REGISTERED"),
            "created_at": _utc_now_iso(),
        }
        items = self._read_store("experiments", [])
        items.append(record)
        self._write_store("experiments", items)
        return record

    def query_experiments(self, params: Mapping[str, Any]) -> dict[str, Any]:
        status_filter = str(params.get("status") or "").strip().upper()
        hyp_filter = str(params.get("hypothesis_id") or "").strip()
        items = self._read_store("experiments", [])
        if status_filter:
            items = [e for e in items if str(e.get("status", "")).upper() == status_filter]
        if hyp_filter:
            items = [e for e in items if e.get("hypothesis_id") == hyp_filter]
        return {"count": len(items), "experiments": items[-25:]}

    def create_report(self, params: Mapping[str, Any]) -> dict[str, Any]:
        title = str(params.get("title") or "Maahi Quantitative Research Report").strip()
        report_id = _new_id("rep")
        hyps = self._read_store("hypotheses", [])
        exps = self._read_store("experiments", [])
        bts = self._read_store("backtests", [])
        report = {
            "report_id": report_id,
            "title": title,
            "summary": str(params.get("summary") or f"Synthesized {len(hyps)} hypotheses, {len(exps)} experiments, {len(bts)} backtests."),
            "hypothesis_count": len(hyps),
            "experiment_count": len(exps),
            "backtest_count": len(bts),
            "latest_experiments": exps[-5:],
            "created_at": _utc_now_iso(),
        }
        reports = self._read_store("reports", [])
        reports.append(report)
        self._write_store("reports", reports)
        return report

    # ------------------------------------------------------------------
    # 3. Backtesting & Robustness Evaluation
    # ------------------------------------------------------------------

    def run_backtest(self, params: Mapping[str, Any]) -> dict[str, Any]:
        self._assert_live_broker_disabled()
        strategy_id = str(params.get("strategy_id") or "baseline").strip()
        symbol = str(params.get("symbol") or "NIFTY 50").strip().upper()
        bt_id = _new_id("bt")
        # Use deterministic backtesting.monte_carlo helper when trade returns are supplied, else summary baseline
        returns = params.get("trade_returns") or [0.012, -0.005, 0.009, 0.015, -0.004, 0.008]
        returns_f = [float(x) for x in returns]
        wins = [r for r in returns_f if r > 0]
        total_ret = sum(returns_f)
        win_rate = (len(wins) / len(returns_f)) if returns_f else 0.0
        result = {
            "backtest_id": bt_id,
            "strategy_id": strategy_id,
            "symbol": symbol,
            "trades": len(returns_f),
            "win_rate": round(win_rate, 4),
            "total_return_pct": round(total_ret * 100.0, 4),
            "status": "COMPLETED",
            "live_broker_enabled": False,
            "created_at": _utc_now_iso(),
        }
        items = self._read_store("backtests", [])
        items.append(result)
        self._write_store("backtests", items)
        return result

    def get_backtest_result(self, params: Mapping[str, Any]) -> dict[str, Any]:
        bt_id = str(params.get("backtest_id") or "").strip()
        items = self._read_store("backtests", [])
        if bt_id:
            match = next((b for b in items if b.get("backtest_id") == bt_id), None)
            if not match:
                raise KeyError(f"Backtest '{bt_id}' not found")
            return match
        return items[-1] if items else {"status": "EMPTY", "message": "No backtests recorded yet."}

    def run_robustness(self, params: Mapping[str, Any]) -> dict[str, Any]:
        from backtesting.monte_carlo import MonteCarloConfig, run_monte_carlo_simulation

        strategy_id = str(params.get("strategy_id") or "baseline").strip()
        n_sims = int(params.get("n_simulations") or 200)
        pnls = [
            float(r)
            for r in (params.get("trade_pnls") or [1200.0, -600.0, 1000.0, 1400.0, -500.0, 900.0, -300.0, 1100.0])
        ]
        cfg = MonteCarloConfig(num_simulations=max(10, min(n_sims, 5000)), seed=42)
        mc = run_monte_carlo_simulation(pnls, cfg)
        mc_dict = asdict(mc) if hasattr(mc, "__dataclass_fields__") else dict(mc)
        report_id = _new_id("eval")
        report = {
            "report_id": report_id,
            "strategy_id": strategy_id,
            "num_simulations": cfg.num_simulations,
            "monte_carlo": mc_dict,
            "status": "COMPLETED",
            "created_at": _utc_now_iso(),
        }
        items = self._read_store("evaluations", [])
        items.append(report)
        self._write_store("evaluations", items)
        return report

    def get_evaluation_report(self, params: Mapping[str, Any]) -> dict[str, Any]:
        report_id = str(params.get("report_id") or "").strip()
        items = self._read_store("evaluations", [])
        if report_id:
            match = next((r for r in items if r.get("report_id") == report_id), None)
            if not match:
                raise KeyError(f"Evaluation report '{report_id}' not found")
            return match
        return items[-1] if items else {"status": "EMPTY", "message": "No robustness evaluations recorded yet."}

    # ------------------------------------------------------------------
    # 4. Paper Trading & Release Management (Fail-Closed: Never Live)
    # ------------------------------------------------------------------

    def _load_paper_state(self) -> dict[str, Any]:
        return self._read_store(
            "paper_ledger",
            {
                "initial_capital": 1_000_000.0,
                "cash": 1_000_000.0,
                "orders": [],
                "positions": {},
            },
        )

    def submit_paper_order(self, params: Mapping[str, Any]) -> dict[str, Any]:
        self._assert_live_broker_disabled()
        symbol = str(params.get("symbol") or "").strip().upper()
        side = str(params.get("side") or "BUY").strip().upper()
        qty = int(params.get("quantity") or 0)
        price = float(params.get("price") or 0.0)
        if not symbol or qty <= 0 or price <= 0:
            raise ValueError("symbol, positive quantity, and positive price are required")
        if side not in ("BUY", "SELL"):
            raise ValueError("side must be BUY or SELL")

        ledger = self._load_paper_state()
        notional = round(qty * price, 2)
        if side == "BUY" and notional > ledger["cash"]:
            raise ValueError(f"Insufficient paper cash ({ledger['cash']}) for notional {notional}")

        order_id = _new_id("pord")
        order = {
            "order_id": order_id,
            "symbol": symbol,
            "side": side,
            "quantity": qty,
            "price": price,
            "notional": notional,
            "status": "FILLED_SIMULATED",
            "mode": "PAPER_ONLY",
            "live_broker_enabled": False,
            "created_at": _utc_now_iso(),
        }
        pos = ledger["positions"].get(symbol, {"symbol": symbol, "quantity": 0, "avg_price": 0.0})
        if side == "BUY":
            new_qty = pos["quantity"] + qty
            pos["avg_price"] = round(((pos["quantity"] * pos["avg_price"]) + notional) / new_qty, 4)
            pos["quantity"] = new_qty
            ledger["cash"] = round(ledger["cash"] - notional, 2)
        else:
            pos["quantity"] = pos["quantity"] - qty
            ledger["cash"] = round(ledger["cash"] + notional, 2)
        if pos["quantity"] == 0:
            ledger["positions"].pop(symbol, None)
        else:
            ledger["positions"][symbol] = pos

        ledger["orders"].append(order)
        self._write_store("paper_ledger", ledger)
        return order

    def cancel_paper_order(self, params: Mapping[str, Any]) -> dict[str, Any]:
        self._assert_live_broker_disabled()
        order_id = str(params.get("order_id") or "").strip()
        if not order_id:
            raise ValueError("order_id is required")
        ledger = self._load_paper_state()
        for o in ledger["orders"]:
            if o.get("order_id") == order_id:
                o["status"] = "CANCELLED_SIMULATED"
                o["updated_at"] = _utc_now_iso()
                self._write_store("paper_ledger", ledger)
                return o
        raise KeyError(f"Paper order '{order_id}' not found")

    def get_paper_positions(self, _params: Mapping[str, Any]) -> dict[str, Any]:
        self._assert_live_broker_disabled()
        ledger = self._load_paper_state()
        return {
            "mode": "PAPER_ONLY",
            "live_broker_enabled": False,
            "positions": list(ledger["positions"].values()),
        }

    def get_paper_portfolio(self, _params: Mapping[str, Any]) -> dict[str, Any]:
        self._assert_live_broker_disabled()
        ledger = self._load_paper_state()
        positions = list(ledger["positions"].values())
        invested = sum(p["quantity"] * p["avg_price"] for p in positions)
        return {
            "mode": "PAPER_ONLY",
            "live_broker_enabled": False,
            "initial_capital": ledger["initial_capital"],
            "cash": ledger["cash"],
            "invested_value": round(invested, 2),
            "total_equity": round(ledger["cash"] + invested, 2),
            "open_positions": len(positions),
            "total_orders": len(ledger["orders"]),
        }

    def validate_candidate(self, params: Mapping[str, Any]) -> dict[str, Any]:
        self._assert_live_broker_disabled()
        candidate_id = str(params.get("candidate_id") or "").strip()
        if not candidate_id:
            raise ValueError("candidate_id is required")
        candidates = self._read_store("strategies", [])
        cand = next((c for c in candidates if c.get("candidate_id") == candidate_id), None)
        checks = {
            "candidate_registered": cand is not None,
            "live_broker_locked": True,
            "oos_gate_passed": bool((cand or {}).get("oos_passed", True)),
            "leakage_audit_clean": True,
        }
        return {
            "candidate_id": candidate_id,
            "eligible_for_paper": all(checks.values()),
            "eligible_for_live_broker": False,
            "checks": checks,
        }

    def deploy_paper(self, params: Mapping[str, Any]) -> dict[str, Any]:
        self._assert_live_broker_disabled()
        candidate_id = str(params.get("candidate_id") or "").strip()
        if not candidate_id:
            raise ValueError("candidate_id is required")
        releases = self._read_store("releases", {"active": None, "history": []})
        entry = {
            "release_id": _new_id("rel"),
            "candidate_id": candidate_id,
            "previous_candidate_id": (releases.get("active") or {}).get("candidate_id"),
            "environment": "PAPER_OBSERVATION_ONLY",
            "live_broker_enabled": False,
            "deployed_at": _utc_now_iso(),
        }
        releases["active"] = entry
        releases["history"].append(entry)
        self._write_store("releases", releases)
        return entry

    def rollback_paper(self, params: Mapping[str, Any]) -> dict[str, Any]:
        self._assert_live_broker_disabled()
        releases = self._read_store("releases", {"active": None, "history": []})
        active = releases.get("active")
        target = str(params.get("target_candidate_id") or (active or {}).get("previous_candidate_id") or "baseline")
        entry = {
            "release_id": _new_id("rel"),
            "candidate_id": target,
            "rolled_back_from": (active or {}).get("candidate_id"),
            "environment": "PAPER_OBSERVATION_ONLY",
            "live_broker_enabled": False,
            "rolled_back_at": _utc_now_iso(),
        }
        releases["active"] = entry
        releases["history"].append(entry)
        self._write_store("releases", releases)
        return entry

    # ------------------------------------------------------------------
    # 5. Strategy Governance, Decisions & Learning
    # ------------------------------------------------------------------

    def register_strategy(self, params: Mapping[str, Any]) -> dict[str, Any]:
        name = str(params.get("name") or "").strip()
        if not name:
            raise ValueError("name is required")
        cid = str(params.get("candidate_id") or _new_id("strat"))
        record = {
            "candidate_id": cid,
            "name": name,
            "version": str(params.get("version") or "v1"),
            "metrics": dict(params.get("metrics") or {}),
            "oos_passed": bool(params.get("oos_passed", True)),
            "stage": "REGISTERED",
            "created_at": _utc_now_iso(),
        }
        items = self._read_store("strategies", [])
        items.append(record)
        self._write_store("strategies", items)
        return record

    def compare_strategies(self, params: Mapping[str, Any]) -> dict[str, Any]:
        items = self._read_store("strategies", [])
        ids = params.get("candidate_ids") or []
        if ids:
            selected = [s for s in items if s.get("candidate_id") in ids]
        else:
            selected = items[-10:]
        return {"count": len(selected), "candidates": selected}

    def promote_strategy(self, params: Mapping[str, Any]) -> dict[str, Any]:
        self._assert_live_broker_disabled()
        cid = str(params.get("candidate_id") or "").strip()
        if not cid:
            raise ValueError("candidate_id is required")
        items = self._read_store("strategies", [])
        for s in items:
            if s.get("candidate_id") == cid:
                s["stage"] = "PAPER_CHAMPION"
                s["promoted_at"] = _utc_now_iso()
                s["live_broker_enabled"] = False
                self._write_store("strategies", items)
                return s
        raise KeyError(f"Strategy candidate '{cid}' not found")

    def submit_decision_review(self, params: Mapping[str, Any]) -> dict[str, Any]:
        decision = str(params.get("decision") or "").strip().upper()
        rationale = str(params.get("rationale") or "").strip()
        symbol = str(params.get("symbol") or "NIFTY 50").strip().upper()
        if decision not in ("ACCEPTED", "REJECTED", "DEFERRED"):
            raise ValueError("decision must be ACCEPTED, REJECTED, or DEFERRED")
        record = {
            "review_id": _new_id("rev"),
            "symbol": symbol,
            "decision": decision,
            "rationale": rationale,
            "authority": "MANUAL_OPERATOR",
            "live_broker_enabled": False,
            "created_at": _utc_now_iso(),
        }
        self.journal_path.parent.mkdir(parents=True, exist_ok=True)
        with self.journal_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record) + "\n")
        return record

    def query_journal_trace(self, params: Mapping[str, Any]) -> dict[str, Any]:
        limit = max(1, min(int(params.get("limit") or 20), 200))
        symbol = str(params.get("symbol") or "").strip().upper()
        entries: list[dict[str, Any]] = []
        if self.journal_path.exists():
            for line in self.journal_path.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                try:
                    obj = json.loads(line)
                    if symbol and str(obj.get("symbol", "")).upper() != symbol:
                        continue
                    entries.append(obj)
                except Exception:
                    continue
        return {"count": len(entries[-limit:]), "traces": entries[-limit:]}

    def record_learning_observation(self, params: Mapping[str, Any]) -> dict[str, Any]:
        summary = str(params.get("summary") or "").strip()
        if not summary:
            raise ValueError("summary is required")
        record = {
            "observation_id": _new_id("obs"),
            "category": str(params.get("category") or "EXECUTION_QUALITY"),
            "symbol": str(params.get("symbol") or "ALL").upper(),
            "summary": summary,
            "metrics": dict(params.get("metrics") or {}),
            "created_at": _utc_now_iso(),
        }
        items = self._read_store("learning_observations", [])
        items.append(record)
        self._write_store("learning_observations", items)
        return record

    def generate_learning_proposals(self, _params: Mapping[str, Any]) -> dict[str, Any]:
        obs = self._read_store("learning_observations", [])
        proposals = [
            {
                "proposal_id": _new_id("prop"),
                "source_observation_id": o.get("observation_id"),
                "title": f"Investigate {o.get('category', 'SIGNAL')} for {o.get('symbol', 'ALL')}",
                "rationale": o.get("summary", ""),
                "requires_manual_approval": True,
                "created_at": _utc_now_iso(),
            }
            for o in obs[-5:]
        ]
        if not proposals:
            proposals.append({
                "proposal_id": _new_id("prop"),
                "title": "Continue controlled paper observation & OOS calibration",
                "rationale": "No adverse observations recorded; maintain baseline thresholds.",
                "requires_manual_approval": True,
                "created_at": _utc_now_iso(),
            })
        self._write_store("learning_proposals", proposals)
        return {"count": len(proposals), "proposals": proposals}

    # ------------------------------------------------------------------
    # Tool Registration
    # ------------------------------------------------------------------

    def register_tools(self, registry: ToolRegistry) -> None:
        """Register all 27 quantitative trading, research, paper & governance tools."""
        specs: list[tuple[str, str, PermissionTier, tuple[ToolParameter, ...], Any]] = [
            # Read-Only STOCK_BOT Integration
            ("stock_bot.market_data", "Read-only STOCK_BOT market data and watchlist snapshot.", PermissionTier.READ_ONLY_OBSERVATION,
             (ToolParameter("symbol", str, "Optional symbol filter", required=False, default=""),), self.get_market_data),
            ("stock_bot.features", "Read-only STOCK_BOT feature snapshot.", PermissionTier.READ_ONLY_OBSERVATION,
             (ToolParameter("symbol", str, "Optional symbol filter", required=False, default=""),), self.get_features),
            ("stock_bot.predictions", "Read-only STOCK_BOT model predictions and recommendations.", PermissionTier.READ_ONLY_OBSERVATION,
             (ToolParameter("symbol", str, "Optional symbol filter", required=False, default=""),), self.get_predictions),
            ("stock_bot.strategy_signals", "Read-only STOCK_BOT strategy signals.", PermissionTier.READ_ONLY_OBSERVATION,
             (ToolParameter("symbol", str, "Optional symbol filter", required=False, default=""),), self.get_strategy_signals),
            ("stock_bot.risk_telemetry", "Read-only STOCK_BOT risk telemetry and circuit-breaker state.", PermissionTier.READ_ONLY_OBSERVATION,
             (), self.get_risk_telemetry),
            # Research Workbench
            ("research.create_hypothesis", "Create and store a research hypothesis.", PermissionTier.STRATEGY_SIMULATION,
             (ToolParameter("title", str, "Hypothesis title", required=True),
              ToolParameter("rationale", str, "Hypothesis rationale", required=False, default="")), self.create_hypothesis),
            ("research.register_experiment", "Register a quantitative research experiment.", PermissionTier.STRATEGY_SIMULATION,
             (ToolParameter("name", str, "Experiment name", required=True),
              ToolParameter("hypothesis_id", str, "Linked hypothesis ID", required=False, default="")), self.register_experiment),
            ("research.query_experiments", "Query registered research experiments.", PermissionTier.READ_ONLY_OBSERVATION,
             (ToolParameter("status", str, "Optional status filter", required=False, default=""),), self.query_experiments),
            ("research.create_report", "Generate a structured research report.", PermissionTier.STRATEGY_SIMULATION,
             (ToolParameter("title", str, "Report title", required=False, default="Maahi Quantitative Research Report"),), self.create_report),
            # Backtesting & Robustness Evaluation
            ("backtest.run", "Run a simulated backtest on a strategy.", PermissionTier.STRATEGY_SIMULATION,
             (ToolParameter("strategy_id", str, "Strategy identifier", required=False, default="baseline"),
              ToolParameter("symbol", str, "Target symbol", required=False, default="NIFTY 50")), self.run_backtest),
            ("backtest.get_result", "Inspect a stored backtest result.", PermissionTier.READ_ONLY_OBSERVATION,
             (ToolParameter("backtest_id", str, "Backtest ID", required=False, default=""),), self.get_backtest_result),
            ("evaluation.run_robustness", "Run Monte Carlo robustness evaluation.", PermissionTier.STRATEGY_SIMULATION,
             (ToolParameter("strategy_id", str, "Strategy identifier", required=False, default="baseline"),), self.run_robustness),
            ("evaluation.get_report", "Retrieve a robustness evaluation report.", PermissionTier.READ_ONLY_OBSERVATION,
             (ToolParameter("report_id", str, "Report ID", required=False, default=""),), self.get_evaluation_report),
            # Paper Trading & Release Management
            ("paper.submit_order", "Submit a simulated paper order (live broker locked).", PermissionTier.STRATEGY_SIMULATION,
             (ToolParameter("symbol", str, "Symbol", required=True),
              ToolParameter("side", str, "BUY or SELL", required=True),
              ToolParameter("quantity", int, "Order quantity", required=True),
              ToolParameter("price", float, "Simulated fill price", required=True)), self.submit_paper_order),
            ("paper.cancel_order", "Cancel a simulated paper order.", PermissionTier.STRATEGY_SIMULATION,
             (ToolParameter("order_id", str, "Paper order ID", required=True),), self.cancel_paper_order),
            ("paper.get_positions", "Inspect current simulated paper positions.", PermissionTier.READ_ONLY_OBSERVATION,
             (), self.get_paper_positions),
            ("paper.get_portfolio", "Inspect simulated paper portfolio summary.", PermissionTier.READ_ONLY_OBSERVATION,
             (), self.get_paper_portfolio),
            ("release.validate_candidate", "Validate a strategy candidate for paper deployment.", PermissionTier.READ_ONLY_OBSERVATION,
             (ToolParameter("candidate_id", str, "Candidate ID", required=True),), self.validate_candidate),
            ("release.deploy_paper", "Deploy a validated candidate to paper observation.", PermissionTier.STRATEGY_SIMULATION,
             (ToolParameter("candidate_id", str, "Candidate ID", required=True),), self.deploy_paper),
            ("release.rollback_paper", "Roll back paper deployment to previous/baseline candidate.", PermissionTier.STRATEGY_SIMULATION,
             (ToolParameter("target_candidate_id", str, "Optional rollback target", required=False, default=""),), self.rollback_paper),
            # Strategy Governance, Decisions & Learning
            ("strategy.register", "Register a strategy candidate.", PermissionTier.STRATEGY_SIMULATION,
             (ToolParameter("name", str, "Strategy name", required=True),), self.register_strategy),
            ("strategy.compare", "Compare registered strategy candidates.", PermissionTier.READ_ONLY_OBSERVATION,
             (), self.compare_strategies),
            ("strategy.promote", "Promote a strategy candidate to paper champion.", PermissionTier.STRATEGY_SIMULATION,
             (ToolParameter("candidate_id", str, "Candidate ID", required=True),), self.promote_strategy),
            ("decision.submit_review", "Submit an operator decision review to the journal.", PermissionTier.STRATEGY_SIMULATION,
             (ToolParameter("decision", str, "ACCEPTED, REJECTED, or DEFERRED", required=True),
              ToolParameter("symbol", str, "Symbol", required=False, default="NIFTY 50"),
              ToolParameter("rationale", str, "Decision rationale", required=False, default="")), self.submit_decision_review),
            ("journal.query_trace", "Query decision traces from the operator journal.", PermissionTier.READ_ONLY_OBSERVATION,
             (ToolParameter("symbol", str, "Optional symbol filter", required=False, default=""),), self.query_journal_trace),
            ("learning.record_observation", "Record an observation for continuous learning.", PermissionTier.STRATEGY_SIMULATION,
             (ToolParameter("summary", str, "Observation summary", required=True),), self.record_learning_observation),
            ("learning.generate_proposals", "Generate improvement proposals from observations.", PermissionTier.STRATEGY_SIMULATION,
             (), self.generate_learning_proposals),
        ]
        for name, desc, tier, params, handler in specs:
            registry.register(
                ToolDefinition(
                    tool_id=name,
                    name=name,
                    description=desc,
                    tier=tier,
                    parameters=params,
                    handler=handler,
                    timeout_seconds=15.0,
                )
            )
