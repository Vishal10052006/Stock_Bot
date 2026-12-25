"""Phase 6 20-Paper-Session Safety Certification Tracker.

Tracks consecutive clean paper sessions (zero unhandled safety events, zero naked
positions, zero SEBI/NSE compliance violations) before tiny live capital is unlocked.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any

DEFAULT_PAPER_CERT_PATH = Path(".stock_bot_runtime/certification/paper_sessions.jsonl")
DEFAULT_REQUIRED_CLEAN_SESSIONS = 20


@dataclass(frozen=True, slots=True)
class PaperSessionRecord:
    session_date: str
    recorded_at_utc: str
    trades: int
    net_pnl_inr: float
    safety_events: int
    naked_positions: int
    compliance_violations: int
    ops_peak: float
    clean: bool
    notes: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True, slots=True)
class PaperCertificationSummary:
    total_sessions: int
    clean_sessions: int
    consecutive_clean_sessions: int
    required_clean_sessions: int
    progress_label: str
    ready_for_tiny_live: bool
    holdout_untouched: bool
    latest_session: dict[str, Any] | None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def record_paper_session(
    *,
    session_date: str,
    trades: int,
    net_pnl_inr: float,
    safety_events: int = 0,
    naked_positions: int = 0,
    compliance_violations: int = 0,
    ops_peak: float = 0.0,
    notes: str = "",
    store_path: str | Path = DEFAULT_PAPER_CERT_PATH,
    required_clean_sessions: int = DEFAULT_REQUIRED_CLEAN_SESSIONS,
) -> PaperCertificationSummary:
    """Append one session audit record and recompute consecutive clean-session progress."""
    is_clean = (
        int(safety_events) == 0
        and int(naked_positions) == 0
        and int(compliance_violations) == 0
        and float(ops_peak) <= 8.0
    )
    rec = PaperSessionRecord(
        session_date=str(session_date).strip(),
        recorded_at_utc=datetime.now(timezone.utc).isoformat(),
        trades=int(trades),
        net_pnl_inr=round(float(net_pnl_inr), 2),
        safety_events=int(safety_events),
        naked_positions=int(naked_positions),
        compliance_violations=int(compliance_violations),
        ops_peak=round(float(ops_peak), 3),
        clean=is_clean,
        notes=str(notes),
    )
    p = Path(store_path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(rec.to_dict(), sort_keys=True) + "\n")
    return get_paper_certification_status(
        store_path=p,
        required_clean_sessions=required_clean_sessions,
    )


def get_paper_certification_status(
    *,
    store_path: str | Path = DEFAULT_PAPER_CERT_PATH,
    required_clean_sessions: int = DEFAULT_REQUIRED_CLEAN_SESSIONS,
    holdout_consumed_path: str | Path = Path("experiments/holdout_consumed.json"),
) -> PaperCertificationSummary:
    p = Path(store_path)
    rows: list[dict[str, Any]] = []
    if p.is_file():
        for line in p.read_text(encoding="utf-8").splitlines():
            s = line.strip()
            if s:
                rows.append(json.loads(s))

    # Deduplicate by latest entry per session_date preserving chronological appearance
    by_date: dict[str, dict[str, Any]] = {}
    for r in rows:
        by_date[str(r.get("session_date", ""))] = r
    ordered = [by_date[k] for k in sorted(by_date.keys()) if k]

    total = len(ordered)
    clean_total = sum(1 for r in ordered if bool(r.get("clean")))
    consec = 0
    for r in reversed(ordered):
        if bool(r.get("clean")):
            consec += 1
        else:
            break

    holdout_untouched = not Path(holdout_consumed_path).exists()
    req = max(1, int(required_clean_sessions))
    ready = consec >= req and holdout_untouched
    return PaperCertificationSummary(
        total_sessions=total,
        clean_sessions=clean_total,
        consecutive_clean_sessions=consec,
        required_clean_sessions=req,
        progress_label=f"{consec} / {req}",
        ready_for_tiny_live=ready,
        holdout_untouched=holdout_untouched,
        latest_session=ordered[-1] if ordered else None,
    )


__all__ = [
    "DEFAULT_PAPER_CERT_PATH",
    "DEFAULT_REQUIRED_CLEAN_SESSIONS",
    "PaperCertificationSummary",
    "PaperSessionRecord",
    "get_paper_certification_status",
    "record_paper_session",
]
