"""Authoritative Paper-Decision Journal for STOCK_BOT Phase 08.3.

Provides an immutable, auditable, and idempotent journal tracing the entire lifecycle:
Research Evidence -> Analysis / Market Context -> Prediction -> Strategy Decision ->
Risk Decision -> Paper Execution -> Outcome.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
import math
from pathlib import Path
from threading import RLock
from typing import Any, Mapping, Sequence
import pandas as pd

from journal.manual_review import ManualOutcomeRecord, ManualOutcomeStatus
from paper.runtime import PaperOrder, PaperOrderStatus
from research.lineage.contracts import (
    DecisionEvidenceLineage,
    ResearchEvidenceRecord,
    _require_aware,
    _sanitize_json_value,
)
from trading.decision.contracts import (
    CanonicalDecisionRecord,
    DecisionStatus,
    EligibilityStatus,
)


class PaperDecisionLifecycleStatus(str, Enum):
    """Lifecycle status of a paper-decision journal entry."""

    DECIDED = "DECIDED"                 # Decision evaluated, awaiting operator or auto review
    BLOCKED = "BLOCKED"                 # Blocked by hard pre-trade gate or input validation
    RISK_REJECTED = "RISK_REJECTED"     # Vetoed by Risk Engine
    NO_TRADE = "NO_TRADE"               # Strategy or operator determined no trade
    ORDER_PENDING = "ORDER_PENDING"     # Paper order generated, pending execution fill
    FILLED = "FILLED"                   # Paper order executed and filled
    CLOSED = "CLOSED"                   # Position closed and outcome resolved
    EXPIRED = "EXPIRED"                 # Decision expired before execution


class PaperOutcomeStatus(str, Enum):
    """Outcome resolution status."""

    PENDING = "PENDING"                 # Trade open or awaiting resolution; outcome not yet observed
    RESOLVED = "RESOLVED"               # Exit observed and P&L realized
    NOT_APPLICABLE = "NOT_APPLICABLE"   # Decision was rejected or no-trade; no outcome exists
    CANCELLED = "CANCELLED"             # Execution cancelled prior to fill


def _compute_entry_audit_hash(payload: Mapping[str, Any]) -> str:
    """Compute deterministic SHA-256 audit digest over canonical entry data."""
    cleaned = _sanitize_json_value(payload)
    canonical = json.dumps(cleaned, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@dataclass(frozen=True, slots=True)
class PaperDecisionJournalEntry:
    """Immutable snapshot of a complete decision-to-outcome pipeline entry."""

    journal_id: str
    decision_id: str
    candidate_id: str
    symbol: str
    decision_time: datetime
    journaled_at: datetime
    lifecycle_status: PaperDecisionLifecycleStatus
    lineage_id: str = ""
    evidence_summary: Mapping[str, Any] = field(default_factory=dict)
    market_context: Mapping[str, Any] = field(default_factory=dict)
    prediction: Mapping[str, Any] = field(default_factory=dict)
    strategy: Mapping[str, Any] = field(default_factory=dict)
    risk: Mapping[str, Any] = field(default_factory=dict)
    paper_execution: Mapping[str, Any] = field(default_factory=dict)
    outcome: Mapping[str, Any] = field(default_factory=dict)
    rejection_reasons: tuple[str, ...] = ()
    policy_version: str = "M4-DECISION-v1.0"
    audit_hash: str = ""
    provenance: Mapping[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        if not self.journal_id.strip():
            raise ValueError("journal_id must not be empty")
        if not self.decision_id.strip():
            raise ValueError("decision_id must not be empty")
        if not self.symbol.strip():
            raise ValueError("symbol must not be empty")

        dec_utc = _require_aware(self.decision_time, "decision_time")
        jour_utc = _require_aware(self.journaled_at, "journaled_at")

        if jour_utc < dec_utc:
            raise ValueError("journaled_at cannot precede decision_time")

        object.__setattr__(self, "symbol", self.symbol.strip().upper())
        object.__setattr__(self, "decision_time", dec_utc)
        object.__setattr__(self, "journaled_at", jour_utc)
        object.__setattr__(self, "rejection_reasons", tuple(self.rejection_reasons))
        object.__setattr__(self, "evidence_summary", dict(self.evidence_summary))
        object.__setattr__(self, "market_context", dict(self.market_context))
        object.__setattr__(self, "prediction", dict(self.prediction))
        object.__setattr__(self, "strategy", dict(self.strategy))
        object.__setattr__(self, "risk", dict(self.risk))
        object.__setattr__(self, "paper_execution", dict(self.paper_execution))
        object.__setattr__(self, "outcome", dict(self.outcome))
        object.__setattr__(self, "provenance", dict(self.provenance))

        expected_hash = self.computed_audit_hash()
        if not self.audit_hash:
            object.__setattr__(self, "audit_hash", expected_hash)
        elif self.audit_hash != expected_hash:
            raise ValueError(
                f"audit_hash '{self.audit_hash}' does not match computed '{expected_hash}'"
            )

    def canonical_dict(self) -> dict[str, Any]:
        """Deterministic dictionary representation."""
        return {
            "journal_id": self.journal_id,
            "decision_id": self.decision_id,
            "candidate_id": self.candidate_id,
            "symbol": self.symbol,
            "decision_time": self.decision_time.isoformat(),
            "journaled_at": self.journaled_at.isoformat(),
            "lifecycle_status": self.lifecycle_status.value,
            "lineage_id": self.lineage_id,
            "evidence_summary": dict(self.evidence_summary),
            "market_context": dict(self.market_context),
            "prediction": dict(self.prediction),
            "strategy": dict(self.strategy),
            "risk": dict(self.risk),
            "paper_execution": dict(self.paper_execution),
            "outcome": dict(self.outcome),
            "rejection_reasons": list(self.rejection_reasons),
            "policy_version": self.policy_version,
            "provenance": dict(self.provenance),
        }

    def computed_audit_hash(self) -> str:
        return _compute_entry_audit_hash(self.canonical_dict())

    def to_dict(self) -> dict[str, Any]:
        data = self.canonical_dict()
        data["audit_hash"] = self.audit_hash
        return data

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> PaperDecisionJournalEntry:
        return cls(
            journal_id=str(data["journal_id"]),
            decision_id=str(data["decision_id"]),
            candidate_id=str(data["candidate_id"]),
            symbol=str(data["symbol"]),
            decision_time=datetime.fromisoformat(str(data["decision_time"])),
            journaled_at=datetime.fromisoformat(str(data["journaled_at"])),
            lifecycle_status=PaperDecisionLifecycleStatus(str(data["lifecycle_status"])),
            lineage_id=str(data.get("lineage_id", "")),
            evidence_summary=dict(data.get("evidence_summary", {})),
            market_context=dict(data.get("market_context", {})),
            prediction=dict(data.get("prediction", {})),
            strategy=dict(data.get("strategy", {})),
            risk=dict(data.get("risk", {})),
            paper_execution=dict(data.get("paper_execution", {})),
            outcome=dict(data.get("outcome", {})),
            rejection_reasons=tuple(str(r) for r in data.get("rejection_reasons", ())),
            policy_version=str(data.get("policy_version", "M4-DECISION-v1.0")),
            audit_hash=str(data.get("audit_hash", "")),
            provenance=dict(data.get("provenance", {})),
        )


class PaperDecisionJournal:
    """Thread-safe, append-only persistent journal for paper decisions and outcomes."""

    _PATH_CACHE: dict[str, dict[str, Any]] = {}
    _GLOBAL_LOCK: RLock = RLock()

    def __init__(
        self,
        path: str | Path = ".stock_bot_runtime/decisions/paper_decision_journal.jsonl",
    ) -> None:
        self.path = Path(path).resolve()
        self._lock = RLock()

    def _get_cache(self) -> dict[str, Any]:
        key = str(self.path)
        with self._GLOBAL_LOCK:
            if key not in self._PATH_CACHE:
                self._PATH_CACHE[key] = {
                    "records": [],
                    "by_decision_id": {},
                    "last_offset": 0,
                    "last_size": 0,
                    "last_mtime": 0.0,
                }
            return self._PATH_CACHE[key]

    def _sync_cache(self) -> None:
        cache = self._get_cache()
        if not self.path.exists():
            cache["records"] = []
            cache["by_decision_id"] = {}
            cache["last_offset"] = 0
            cache["last_size"] = 0
            cache["last_mtime"] = 0.0
            return

        stat = self.path.stat()
        ino = getattr(stat, "st_ino", None)
        if (
            stat.st_size == cache["last_size"]
            and stat.st_mtime == cache["last_mtime"]
            and ino == cache.get("last_ino")
        ):
            return

        if stat.st_size < cache["last_size"] or (
            cache.get("last_ino") is not None and ino != cache.get("last_ino")
        ):
            cache["records"] = []
            cache["by_decision_id"] = {}
            cache["last_offset"] = 0

        with self.path.open("r", encoding="utf-8") as handle:
            if cache["last_offset"] > 0:
                handle.seek(cache["last_offset"])
            for line in handle:
                line_str = line.strip()
                if not line_str:
                    continue
                try:
                    payload = json.loads(line_str)
                    entry = PaperDecisionJournalEntry.from_dict(payload)
                    cache["records"].append(entry)
                    # Latest entry for this decision_id overrides prior lifecycle states
                    cache["by_decision_id"][entry.decision_id] = entry
                except Exception:
                    continue
            cache["last_offset"] = handle.tell()
        cache["last_size"] = stat.st_size
        cache["last_mtime"] = stat.st_mtime
        cache["last_ino"] = ino

    def record_decision(
        self,
        decision: CanonicalDecisionRecord,
        *,
        lineage: DecisionEvidenceLineage | None = None,
        journaled_at: datetime | None = None,
    ) -> PaperDecisionJournalEntry:
        """Record the initial decision evaluation stage.

        Captures Evidence -> Context -> Prediction -> Strategy -> Risk.
        Idempotent: repeating the identical call returns the existing entry.
        """
        if not isinstance(decision, CanonicalDecisionRecord):
            raise TypeError("decision must be a CanonicalDecisionRecord")

        now = journaled_at or datetime.now(timezone.utc)
        if now.tzinfo is None:
            now = now.replace(tzinfo=timezone.utc)

        with self._lock:
            self._sync_cache()
            cache = self._get_cache()
            existing = cache["by_decision_id"].get(decision.decision_id)
            if existing is not None:
                # Idempotent check
                if existing.decision_id == decision.decision_id and existing.symbol == decision.symbol:
                    return existing

            # Determine initial lifecycle status
            if decision.risk_assessment.get("status") in {"REJECTED", "VETOED"} or not decision.risk_assessment.get("approved", True):
                status = PaperDecisionLifecycleStatus.RISK_REJECTED
            elif decision.is_blocked:
                status = PaperDecisionLifecycleStatus.BLOCKED
            elif decision.strategy_assessment.get("direction") in {"WAIT", "HOLD", "NO_TRADE"}:
                status = PaperDecisionLifecycleStatus.NO_TRADE
            elif decision.decision_status is DecisionStatus.EXPIRED:
                status = PaperDecisionLifecycleStatus.EXPIRED
            else:
                status = PaperDecisionLifecycleStatus.DECIDED

            lineage_id = ""
            evidence_summary: dict[str, Any] = {}
            if lineage is not None:
                lineage_id = lineage.composite_lineage_hash
                evidence_summary = {
                    "lineage_hash": lineage.composite_lineage_hash,
                    "evidence_count": len(lineage.evidence_records),
                    "evidence_ids": [e.evidence_id for e in lineage.evidence_records],
                    "validation_status": lineage.validation_status,
                }
            elif decision.evidence_references:
                evidence_summary = dict(decision.evidence_references)

            # Ensure journaled_at >= decision_time
            if now < decision.decision_time:
                now = decision.decision_time

            journal_id = f"JRN-{decision.decision_id[:16]}-{int(now.timestamp())}"
            entry = PaperDecisionJournalEntry(
                journal_id=journal_id,
                decision_id=decision.decision_id,
                candidate_id=decision.candidate_id,
                symbol=decision.symbol,
                decision_time=decision.decision_time,
                journaled_at=now,
                lifecycle_status=status,
                lineage_id=lineage_id,
                evidence_summary=evidence_summary,
                market_context=decision.market_data_status,
                prediction=decision.prediction_assessment,
                strategy=decision.strategy_assessment,
                risk=decision.risk_assessment,
                paper_execution={},
                outcome={
                    "status": (
                        PaperOutcomeStatus.NOT_APPLICABLE.value
                        if status in {PaperDecisionLifecycleStatus.BLOCKED, PaperDecisionLifecycleStatus.RISK_REJECTED, PaperDecisionLifecycleStatus.NO_TRADE}
                        else PaperOutcomeStatus.PENDING.value
                    )
                },
                rejection_reasons=decision.reason_codes,
                policy_version=decision.policy_version,
                provenance={
                    "engine": "trading.decision.pipeline",
                    "authority": "OBSERVATION_ONLY",
                    "live_broker_locked": "true",
                },
            )

            self._append_to_disk(entry)
            return entry

    def record_execution(
        self,
        decision_id: str,
        *,
        order: PaperOrder | Mapping[str, Any],
        paper_run_id: str | None = None,
        executed_at: datetime | None = None,
    ) -> PaperDecisionJournalEntry:
        """Link a paper order execution to an existing decision record."""
        with self._lock:
            self._sync_cache()
            cache = self._get_cache()
            prior = cache["by_decision_id"].get(decision_id)
            if prior is None:
                raise ValueError(f"decision_id '{decision_id}' does not exist in journal")

            if prior.lifecycle_status in {
                PaperDecisionLifecycleStatus.BLOCKED,
                PaperDecisionLifecycleStatus.RISK_REJECTED,
            }:
                raise ValueError(
                    f"cannot execute decision '{decision_id}': lifecycle status is {prior.lifecycle_status.value}"
                )

            # Extract order fields
            if isinstance(order, PaperOrder):
                exec_dict = {
                    "order_timestamp": order.timestamp.isoformat(),
                    "requested_price": order.requested_price,
                    "fill_price": order.fill_price,
                    "quantity": order.quantity,
                    "status": order.status.value,
                    "fees": order.fees,
                    "slippage_cost": order.slippage_cost,
                    "reason": order.reason,
                    "direction": order.direction.value,
                    "paper_run_id": paper_run_id,
                }
                new_status = (
                    PaperDecisionLifecycleStatus.FILLED
                    if order.status is PaperOrderStatus.FILLED
                    else PaperDecisionLifecycleStatus.BLOCKED
                )
            else:
                exec_dict = dict(order)
                if paper_run_id:
                    exec_dict["paper_run_id"] = paper_run_id
                new_status = PaperDecisionLifecycleStatus.FILLED

            now = executed_at or datetime.now(timezone.utc)
            if now.tzinfo is None:
                now = now.replace(tzinfo=timezone.utc)
            if now < prior.decision_time:
                now = prior.decision_time

            # Update entry with execution stage
            journal_id = f"JRN-EXEC-{decision_id[:12]}-{int(now.timestamp())}"
            updated = PaperDecisionJournalEntry(
                journal_id=journal_id,
                decision_id=prior.decision_id,
                candidate_id=prior.candidate_id,
                symbol=prior.symbol,
                decision_time=prior.decision_time,
                journaled_at=now,
                lifecycle_status=new_status,
                lineage_id=prior.lineage_id,
                evidence_summary=prior.evidence_summary,
                market_context=prior.market_context,
                prediction=prior.prediction,
                strategy=prior.strategy,
                risk=prior.risk,
                paper_execution=exec_dict,
                outcome=prior.outcome,
                rejection_reasons=prior.rejection_reasons,
                policy_version=prior.policy_version,
                provenance=prior.provenance,
            )

            self._append_to_disk(updated)
            return updated

    def record_outcome(
        self,
        decision_id: str,
        *,
        outcome: ManualOutcomeRecord | Mapping[str, Any],
        resolved_at: datetime | None = None,
    ) -> PaperDecisionJournalEntry:
        """Link an outcome resolution to an existing decision and execution record."""
        with self._lock:
            self._sync_cache()
            cache = self._get_cache()
            prior = cache["by_decision_id"].get(decision_id)
            if prior is None:
                raise ValueError(f"decision_id '{decision_id}' does not exist in journal")

            if isinstance(outcome, ManualOutcomeRecord):
                outcome_dict = {
                    "outcome_id": outcome.outcome_id,
                    "status": outcome.status.value,
                    "result": outcome.result,
                    "execution_timestamp": outcome.execution_timestamp.isoformat() if outcome.execution_timestamp else None,
                    "entry_price": outcome.entry_price,
                    "exit_timestamp": outcome.exit_timestamp.isoformat() if outcome.exit_timestamp else None,
                    "exit_price": outcome.exit_price,
                    "quantity": outcome.quantity,
                    "fees": outcome.fees,
                    "slippage_cost": outcome.slippage_cost,
                    "net_pnl": outcome.net_pnl,
                    "note": outcome.note,
                }
                lifecycle_status = (
                    PaperDecisionLifecycleStatus.CLOSED
                    if outcome.status is ManualOutcomeStatus.CLOSED
                    else prior.lifecycle_status
                )
            else:
                outcome_dict = dict(outcome)
                lifecycle_status = PaperDecisionLifecycleStatus.CLOSED

            now = resolved_at or datetime.now(timezone.utc)
            if now.tzinfo is None:
                now = now.replace(tzinfo=timezone.utc)
            if now < prior.decision_time:
                now = prior.decision_time

            # Verify P&L and fee accounting consistency if present
            net_pnl = outcome_dict.get("net_pnl")
            entry_p = outcome_dict.get("entry_price") or prior.paper_execution.get("fill_price")
            exit_p = outcome_dict.get("exit_price")
            qty = outcome_dict.get("quantity") or prior.paper_execution.get("quantity")
            fees = outcome_dict.get("fees") or prior.paper_execution.get("fees") or 0.0
            slippage = outcome_dict.get("slippage_cost") or prior.paper_execution.get("slippage_cost") or 0.0

            if (
                net_pnl is not None
                and entry_p is not None
                and exit_p is not None
                and qty is not None
            ):
                gross_pnl = (float(exit_p) - float(entry_p)) * float(qty)
                outcome_dict["gross_pnl"] = round(gross_pnl, 4)
                expected_net = gross_pnl - (float(fees) + float(slippage))
                outcome_dict["expected_net_pnl"] = round(expected_net, 4)

            journal_id = f"JRN-OUT-{decision_id[:12]}-{int(now.timestamp())}"
            updated = PaperDecisionJournalEntry(
                journal_id=journal_id,
                decision_id=prior.decision_id,
                candidate_id=prior.candidate_id,
                symbol=prior.symbol,
                decision_time=prior.decision_time,
                journaled_at=now,
                lifecycle_status=lifecycle_status,
                lineage_id=prior.lineage_id,
                evidence_summary=prior.evidence_summary,
                market_context=prior.market_context,
                prediction=prior.prediction,
                strategy=prior.strategy,
                risk=prior.risk,
                paper_execution=prior.paper_execution,
                outcome=outcome_dict,
                rejection_reasons=prior.rejection_reasons,
                policy_version=prior.policy_version,
                provenance=prior.provenance,
            )

            self._append_to_disk(updated)
            return updated

    def _append_to_disk(self, entry: PaperDecisionJournalEntry) -> None:
        """Safely append entry to storage."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        line = json.dumps(entry.to_dict(), sort_keys=True) + "\n"
        with self.path.open("a", encoding="utf-8") as handle:
            handle.write(line)
        self._sync_cache()

    def get_entry(self, decision_id: str) -> PaperDecisionJournalEntry | None:
        """Get the latest state of an entry by decision_id."""
        with self._lock:
            self._sync_cache()
            cache = self._get_cache()
            return cache["by_decision_id"].get(decision_id)

    def query(
        self,
        *,
        symbol: str | None = None,
        as_of: datetime | pd.Timestamp | None = None,
        lifecycle_status: PaperDecisionLifecycleStatus | str | None = None,
        candidate_id: str | None = None,
    ) -> tuple[PaperDecisionJournalEntry, ...]:
        """Point-in-time causal query."""
        with self._lock:
            self._sync_cache()
            cache = self._get_cache()
            entries = list(cache["by_decision_id"].values())

        if as_of is not None:
            as_of_utc = _require_aware(as_of, "as_of")
            entries = [e for e in entries if e.decision_time <= as_of_utc]

        if symbol is not None:
            norm_sym = symbol.strip().upper()
            entries = [e for e in entries if e.symbol == norm_sym]

        if candidate_id is not None:
            norm_cid = candidate_id.strip()
            entries = [e for e in entries if e.candidate_id == norm_cid]

        if lifecycle_status is not None:
            status_val = (
                lifecycle_status.value
                if isinstance(lifecycle_status, PaperDecisionLifecycleStatus)
                else str(lifecycle_status)
            )
            entries = [e for e in entries if e.lifecycle_status.value == status_val]

        return tuple(sorted(entries, key=lambda e: (e.decision_time, e.decision_id)))

    def count(self) -> int:
        """Total number of unique decisions tracked."""
        with self._lock:
            self._sync_cache()
            cache = self._get_cache()
            return len(cache["by_decision_id"])

    def verify_integrity(self) -> dict[str, Any]:
        """Audit all journal records on disk for cryptographic and causal integrity."""
        with self._lock:
            self._sync_cache()
            cache = self._get_cache()
            records = list(cache["records"])

        valid_count = 0
        corrupted_count = 0
        causality_violations = 0
        errors: list[str] = []

        for r in records:
            # 1. Audit hash check
            expected_hash = r.computed_audit_hash()
            if r.audit_hash != expected_hash:
                corrupted_count += 1
                errors.append(
                    f"Hash mismatch in entry '{r.journal_id}': declared '{r.audit_hash[:16]}...' != computed '{expected_hash[:16]}...'"
                )
                continue

            # 2. Causal sequence check: decision_time <= journaled_at
            if r.journaled_at < r.decision_time:
                causality_violations += 1
                errors.append(
                    f"Causality violation in entry '{r.journal_id}': journaled_at ({r.journaled_at}) < decision_time ({r.decision_time})"
                )
                continue

            valid_count += 1

        return {
            "total_records": len(records),
            "unique_decisions": len(cache["by_decision_id"]),
            "valid_records": valid_count,
            "corrupted_records": corrupted_count,
            "causality_violations": causality_violations,
            "is_healthy": corrupted_count == 0 and causality_violations == 0,
            "errors": errors,
        }
