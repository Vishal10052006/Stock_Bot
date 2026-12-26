"""M5: Governed Self-Learning Log & Feature Drift Monitor (auto_applied_trading_changes == 0)."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any, Mapping
import uuid

from jarvis.config import DEFAULT_RUNTIME_DIR

VALID_STATUSES = frozenset({"NEEDS_DATA", "VALIDATED", "APPROVED", "REJECTED", "SHADOW"})
PSI_REVIEW_THRESHOLD = 0.25


class LearningGovernor:
    """Append-only governed learning log; never auto-applies trading/strategy changes."""

    def __init__(self, *, runtime_dir: Path | None = None) -> None:
        self.runtime_dir = Path(runtime_dir or DEFAULT_RUNTIME_DIR)
        self.log_path = self.runtime_dir / "maahi_workbench" / "governed_learning_log.jsonl"
        self.drift_path = self.runtime_dir / "maahi_workbench" / "feature_drift_reviews.jsonl"

    @property
    def auto_applied_trading_changes(self) -> int:
        # Enforced invariant: Maahi never auto-applies strategy/model/risk changes.
        return 0

    def _append(self, path: Path, rec: Mapping[str, Any]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(dict(rec), default=str) + "\n")

    def _read_all(self, path: Path, limit: int = 200) -> list[dict[str, Any]]:
        if not path.exists():
            return []
        rows: list[dict[str, Any]] = []
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                rows.append(json.loads(line))
            except Exception:
                continue
        return rows[-limit:]

    def record_lesson(
        self,
        *,
        lesson: str,
        evidence: Mapping[str, Any],
        source_run_ids: list[str] | tuple[str, ...],
        proposed_change: str,
        status: str = "NEEDS_DATA",
        category: str = "OPERATIONAL",
    ) -> dict[str, Any]:
        st = status.upper()
        if st not in VALID_STATUSES:
            raise ValueError(f"Invalid learning status '{st}'; expected one of {sorted(VALID_STATUSES)}")
        rec = {
            "lesson_id": f"LRN-{uuid.uuid4().hex[:8]}",
            "category": category.upper(),
            "lesson": lesson.strip(),
            "evidence": dict(evidence),
            "source_run_ids": list(source_run_ids),
            "proposed_change": proposed_change.strip(),
            "status": st,
            "auto_applied": False,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        self._append(self.log_path, rec)
        return rec

    def approve_operational_lesson(self, lesson_id: str, *, operator: str = "OPERATOR") -> dict[str, Any]:
        rows = self._read_all(self.log_path, limit=500)
        target = next((r for r in rows if r.get("lesson_id") == lesson_id), None)
        if not target:
            raise KeyError(f"Lesson '{lesson_id}' not found")
        if target.get("category") != "OPERATIONAL":
            raise PermissionError("Model/strategy proposals may only run in SHADOW mode after OOS + cost-stress validation.")
        rec = dict(target)
        rec["status"] = "APPROVED"
        rec["approved_by"] = operator
        rec["approved_at"] = datetime.now(timezone.utc).isoformat()
        self._append(self.log_path, rec)
        return rec

    def evaluate_feature_drift(self, feature_psi: Mapping[str, float]) -> dict[str, Any]:
        """Flag features with PSI > 0.25 for review only (never auto-retrain)."""
        reviews: list[dict[str, Any]] = []
        for feat, psi in feature_psi.items():
            val = float(psi)
            status = "REVIEW_REQUIRED" if val > PSI_REVIEW_THRESHOLD else ("WATCH" if val >= 0.1 else "STABLE")
            item = {"feature": feat, "psi": round(val, 4), "status": status}
            reviews.append(item)
            if val > PSI_REVIEW_THRESHOLD:
                self._append(self.drift_path, {**item, "action": "REVIEW_ONLY_NO_AUTO_RETRAIN", "timestamp": datetime.now(timezone.utc).isoformat()})
        return {
            "threshold": PSI_REVIEW_THRESHOLD,
            "features": reviews,
            "review_required_count": sum(1 for r in reviews if r["status"] == "REVIEW_REQUIRED"),
            "auto_applied_trading_changes": self.auto_applied_trading_changes,
        }

    def ingest_trade_outcomes(
        self,
        closed_trades: list[dict[str, Any]],
        performance_summary: Mapping[str, Any] | None = None,
        *,
        session_date: str | None = None,
    ) -> dict[str, Any]:
        """Record governed, non-auto-applied lessons from closed paper trades."""
        perf = dict(performance_summary or {})
        date_key = session_date or datetime.now(timezone.utc).strftime("%Y-%m-%d")
        total = len(closed_trades)
        if total == 0:
            return {"recorded": [], "skipped": "no_closed_trades", "auto_applied_trading_changes": 0}

        net_pnl = float(perf.get("net_pnl") if perf.get("net_pnl") is not None else sum(float(t.get("realized_pnl") or 0.0) for t in closed_trades))
        dedup_tag = f"trades:{date_key}:{total}:{round(net_pnl, 2)}"
        existing = self._read_all(self.log_path, limit=300)
        if any(dedup_tag in (r.get("source_run_ids") or []) for r in existing):
            return {"recorded": [], "skipped": "already_ingested", "tag": dedup_tag, "auto_applied_trading_changes": 0}

        wins = [t for t in closed_trades if float(t.get("realized_pnl") or 0.0) > 0]
        losses = [t for t in closed_trades if float(t.get("realized_pnl") or 0.0) < 0]
        flat = [t for t in closed_trades if float(t.get("realized_pnl") or 0.0) == 0.0]
        sl_hits = [t for t in closed_trades if "STOP_LOSS" in str(t.get("current_trade_status") or "").upper()]
        symbols = sorted({str(t.get("symbol") or "") for t in closed_trades if t.get("symbol")})
        avg_r = perf.get("average_r_multiple")

        recorded: list[dict[str, Any]] = []
        if losses or wins:
            loss_syms = ", ".join(f"{t.get('symbol')}({t.get('realized_pnl')})" for t in losses[:6])
            recorded.append(self.record_lesson(
                lesson=f"Paper session {date_key}: {total} closed ({len(wins)}W/{len(losses)}L/{len(flat)}BE), net P&L ₹{net_pnl:.2f}, SL hits {len(sl_hits)}, avg R={avg_r}",
                evidence={
                    "date": date_key,
                    "closed_trades": total,
                    "wins": len(wins),
                    "losses": len(losses),
                    "breakeven": len(flat),
                    "stop_loss_hits": len(sl_hits),
                    "net_pnl": round(net_pnl, 2),
                    "symbols": symbols,
                    "sample_losses": loss_syms,
                },
                source_run_ids=[dedup_tag],
                proposed_change="Review SL placement & short/long regime filter in shadow mode (offline OOS + cost stress required; never auto-applied).",
                status="NEEDS_DATA",
                category="STRATEGY_REVIEW",
            ))

        if flat and len(flat) >= max(3, total // 3):
            recorded.append(self.record_lesson(
                lesson=f"Operational exit audit {date_key}: {len(flat)}/{total} trades closed at entry price (₹0.00 P&L).",
                evidence={
                    "date": date_key,
                    "flat_exits": len(flat),
                    "total_closed": total,
                    "symbols": sorted({str(t.get("symbol") or "") for t in flat if t.get("symbol")}),
                },
                source_run_ids=[dedup_tag],
                proposed_change="Verify end-of-day/auto-exit LTP lookup so closed paper trades record live exit price instead of entry price.",
                status="VALIDATED",
                category="OPERATIONAL",
            ))

        return {
            "recorded": recorded,
            "tag": dedup_tag,
            "auto_applied_trading_changes": self.auto_applied_trading_changes,
        }

    def summary(self) -> dict[str, Any]:
        lessons = self._read_all(self.log_path, limit=100)
        drift_items = self._read_all(self.drift_path, limit=50)
        return {
            "lessons": lessons,
            "entries": lessons,
            "drift_reviews": drift_items,
            "auto_applied_trading_changes": self.auto_applied_trading_changes,
            "as_of": datetime.now(timezone.utc).isoformat(),
        }
