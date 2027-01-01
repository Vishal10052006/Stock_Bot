"""Primitive 5 (Learning): Append-only JSONL trace & operator feedback logger."""

from __future__ import annotations

from datetime import datetime
import json
from pathlib import Path
import threading
from typing import Any, Mapping
from uuid import uuid4
from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")


class MaahiTraceLogger:
    """Append-only JSONL interaction trace logger for routing/prompt auditing.

    Never auto-applies trading/strategy/RMS changes (auto_applied_trading_changes == 0).
    """

    def __init__(self, log_path: str | Path = Path(".stock_bot_runtime/maahi_traces.jsonl")) -> None:
        self.log_path = Path(log_path)
        self._lock = threading.RLock()

    @property
    def auto_applied_trading_changes(self) -> int:
        return 0

    def _append(self, rec: Mapping[str, Any]) -> None:
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        with self._lock, self.log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(dict(rec), default=str) + "\n")

    def log_interaction(
        self,
        *,
        conversation_id: str,
        query: str,
        intent: str,
        mode: str,
        model: str,
        tools_called: list[dict[str, Any]],
        total_latency_ms: float,
        fallback_used: bool,
        llm_error: str | None = None,
        pending_action_token: str | None = None,
        steps: int = 1,
    ) -> dict[str, Any]:
        rec = {
            "trace_id": f"MTRC-{uuid4().hex[:10]}",
            "event_type": "interaction",
            "conversation_id": str(conversation_id),
            "query": str(query)[:500],
            "intent": str(intent),
            "mode": str(mode),
            "model": str(model),
            "steps": int(steps),
            "tools_called": [
                {
                    "tool": str(t.get("tool") or ""),
                    "status": str(t.get("status") or ""),
                    "latency_ms": float(t.get("latency_ms") or 0.0),
                }
                for t in tools_called
            ],
            "total_latency_ms": round(float(total_latency_ms), 2),
            "fallback_used": bool(fallback_used),
            "llm_error": str(llm_error)[:240] if llm_error else None,
            "pending_action_token": pending_action_token,
            "auto_applied_trading_changes": 0,
            "timestamp_ist": datetime.now(IST).isoformat(),
        }
        self._append(rec)
        return rec

    def log_feedback(self, trace_id: str, rating: str, *, note: str = "") -> dict[str, Any]:
        norm = str(rating or "").strip().lower()
        if norm not in {"up", "down", "thumbs_up", "thumbs_down"}:
            raise ValueError(f"Unsupported feedback rating: {rating!r}")
        rec = {
            "event_type": "feedback",
            "trace_id": str(trace_id),
            "rating": "up" if "up" in norm else "down",
            "note": str(note)[:300],
            "timestamp_ist": datetime.now(IST).isoformat(),
        }
        self._append(rec)
        return rec

    def recent_traces(self, *, limit: int = 25) -> list[dict[str, Any]]:
        if not self.log_path.exists():
            return []
        try:
            lines = self.log_path.read_text(encoding="utf-8", errors="replace").splitlines()
        except OSError:
            return []
        out: list[dict[str, Any]] = []
        for line in reversed(lines):
            if not line.strip():
                continue
            try:
                obj = json.loads(line)
                if isinstance(obj, dict):
                    out.append(obj)
            except json.JSONDecodeError:
                continue
            if len(out) >= limit:
                break
        return out
