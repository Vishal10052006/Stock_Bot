"""Proof-of-work NodeReceipt contract for Stock_Bot workflow observability.

Every workflow node records append-only, hash-chained receipts under the
runtime directory. Read models derive node status strictly from receipts
and effective-state staleness checks — never from wall-clock schedule alone.
"""

from __future__ import annotations

import hashlib
import json
import os
import socket
import sys
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

VALID_RECEIPT_STATES = frozenset(
    {"SCHEDULED", "RUNNING", "SUCCEEDED", "FAILED", "SKIPPED", "STALE"}
)
EFFECTIVE_EXTRA_STATES = frozenset({"NOT_INSTRUMENTED", "NOT_IMPLEMENTED", "IDLE"})
TRADING_DAY_ONLY_NODES = frozenset(
    {"data_collecting", "feature_building", "prediction_inference"}
)
DEFAULT_RUNTIME_DIR = Path(".stock_bot_runtime")
DEFAULT_HEARTBEAT_MULTIPLIER = 3.0


def default_writer_info() -> dict[str, Any]:
    proc = Path(sys.argv[0]).name if sys.argv and sys.argv[0] else "python"
    return {
        "process_name": proc or "python",
        "pid": os.getpid(),
        "hostname": socket.gethostname(),
    }


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def utc_now_iso() -> str:
    return utc_now().isoformat()


def parse_iso_ts(value: str | None) -> datetime | None:
    if not value:
        return None
    raw = str(value).strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    dt = datetime.fromisoformat(raw)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def compute_file_sha256(path: str | Path) -> str | None:
    p = Path(path)
    if not p.exists() or not p.is_file():
        return None
    digest = hashlib.sha256()
    with p.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def resolve_runtime_dir(runtime_dir: str | Path | None = None) -> Path:
    if runtime_dir is not None:
        return Path(runtime_dir)
    env_dir = os.environ.get("STOCK_BOT_RUNTIME_DIR")
    if env_dir:
        return Path(env_dir)
    return DEFAULT_RUNTIME_DIR


@dataclass(frozen=True)
class NodeReceipt:
    node_id: str
    run_id: str
    trigger: str
    state: str
    started_at: str | None = None
    finished_at: str | None = None
    last_heartbeat: str | None = None
    expected_every: float | None = None
    inputs_fingerprint: str | None = None
    outputs: dict[str, Any] = field(default_factory=dict)
    stage: str | None = None
    progress: float | None = None
    reason: str | None = None
    error: str | None = None
    recorded_at: str = field(default_factory=utc_now_iso)
    writer: dict[str, Any] = field(default_factory=default_writer_info)
    prev_hash: str | None = None
    record_hash: str | None = None

    def __post_init__(self) -> None:
        if self.state not in VALID_RECEIPT_STATES:
            raise ValueError(
                f"Invalid NodeReceipt state {self.state!r}; expected one of {sorted(VALID_RECEIPT_STATES)}"
            )

    def canonical_payload(self) -> dict[str, Any]:
        return {
            "node_id": self.node_id,
            "run_id": self.run_id,
            "trigger": self.trigger,
            "state": self.state,
            "started_at": self.started_at,
            "finished_at": self.finished_at,
            "last_heartbeat": self.last_heartbeat,
            "expected_every": self.expected_every,
            "inputs_fingerprint": self.inputs_fingerprint,
            "outputs": self.outputs,
            "stage": self.stage,
            "progress": self.progress,
            "reason": self.reason,
            "error": self.error,
            "recorded_at": self.recorded_at,
            "writer": self.writer,
            "prev_hash": self.prev_hash,
        }

    def compute_hash(self, *, include_writer: bool = True) -> str:
        payload = self.canonical_payload()
        if not include_writer:
            payload.pop("writer", None)
        encoded = json.dumps(
            payload, sort_keys=True, separators=(",", ":"), default=str
        ).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    def with_hash(self, prev_hash: str | None = None) -> "NodeReceipt":
        base = NodeReceipt(
            node_id=self.node_id,
            run_id=self.run_id,
            trigger=self.trigger,
            state=self.state,
            started_at=self.started_at,
            finished_at=self.finished_at,
            last_heartbeat=self.last_heartbeat,
            expected_every=self.expected_every,
            inputs_fingerprint=self.inputs_fingerprint,
            outputs=dict(self.outputs or {}),
            stage=self.stage,
            progress=self.progress,
            reason=self.reason,
            error=self.error,
            recorded_at=self.recorded_at,
            writer=dict(self.writer or default_writer_info()),
            prev_hash=prev_hash if prev_hash is not None else self.prev_hash,
            record_hash=None,
        )
        digest = base.compute_hash()
        return NodeReceipt(
            **{**asdict(base), "record_hash": digest},
        )

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "NodeReceipt":
        return cls(
            node_id=str(data["node_id"]),
            run_id=str(data["run_id"]),
            trigger=str(data.get("trigger") or "unknown"),
            state=str(data["state"]),
            started_at=data.get("started_at"),
            finished_at=data.get("finished_at"),
            last_heartbeat=data.get("last_heartbeat"),
            expected_every=data.get("expected_every"),
            inputs_fingerprint=data.get("inputs_fingerprint"),
            outputs=dict(data.get("outputs") or {}),
            stage=data.get("stage"),
            progress=data.get("progress"),
            reason=data.get("reason"),
            error=data.get("error"),
            recorded_at=str(data.get("recorded_at") or utc_now_iso()),
            writer=dict(data.get("writer") or {}),
            prev_hash=data.get("prev_hash"),
            record_hash=data.get("record_hash"),
        )


@dataclass(frozen=True)
class EffectiveNodeStatus:
    node_id: str
    effective_state: str
    raw_state: str | None
    run_id: str | None
    trigger: str | None
    started_at: str | None
    finished_at: str | None
    last_heartbeat: str | None
    expected_every: float | None
    inputs_fingerprint: str | None
    outputs: dict[str, Any]
    stage: str | None
    progress: float | None
    reason: str | None
    error: str | None
    integrity_ok: bool = True
    duration_seconds: float | None = None
    instrumented: bool = True
    writer: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


class ReceiptStore:
    """Append-only, hash-chained JSONL store for NodeReceipts."""

    def __init__(self, runtime_dir: str | Path | None = None) -> None:
        self.runtime_dir = resolve_runtime_dir(runtime_dir)
        self.receipts_dir = self.runtime_dir / "receipts"

    def path_for(self, node_id: str) -> Path:
        safe_id = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in node_id)
        return self.receipts_dir / f"{safe_id}.jsonl"

    def append(self, receipt: NodeReceipt) -> NodeReceipt:
        self.receipts_dir.mkdir(parents=True, exist_ok=True)
        path = self.path_for(receipt.node_id)
        prev_hash: str | None = None
        if path.exists():
            records, _ = self.read_all_with_integrity(receipt.node_id)
            if records:
                prev_hash = records[-1].record_hash
        hashed = receipt.with_hash(prev_hash=prev_hash)
        line = json.dumps(hashed.to_dict(), sort_keys=True, default=str)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(line + "\n")
        return hashed

    def read_all_with_integrity(self, node_id: str) -> tuple[list[NodeReceipt], str | None]:
        path = self.path_for(node_id)
        if not path.exists():
            return [], None
        receipts: list[NodeReceipt] = []
        expected_prev: str | None = None
        with path.open("r", encoding="utf-8") as handle:
            for idx, raw_line in enumerate(handle, start=1):
                line = raw_line.strip()
                if not line:
                    continue
                try:
                    payload = json.loads(line)
                    rec = NodeReceipt.from_dict(payload)
                except Exception as exc:
                    return receipts, f"corrupt receipt JSON at line {idx}: {exc}"
                if rec.prev_hash != expected_prev:
                    return (
                        receipts,
                        f"hash chain mismatch at line {idx}: expected prev_hash={expected_prev}, got {rec.prev_hash}",
                    )
                actual_hash = rec.compute_hash(include_writer=("writer" in payload))
                if rec.record_hash != actual_hash:
                    return (
                        receipts,
                        f"record hash mismatch at line {idx}: expected {actual_hash}, got {rec.record_hash}",
                    )
                receipts.append(rec)
                expected_prev = rec.record_hash
        return receipts, None

    def read_all(self, node_id: str) -> list[NodeReceipt]:
        receipts, _ = self.read_all_with_integrity(node_id)
        return receipts

    def latest(self, node_id: str) -> tuple[NodeReceipt | None, str | None]:
        receipts, err = self.read_all_with_integrity(node_id)
        if not receipts:
            return None, err
        return receipts[-1], err

    def list_node_ids(self) -> list[str]:
        if not self.receipts_dir.exists():
            return []
        return sorted(p.stem for p in self.receipts_dir.glob("*.jsonl"))


class ReceiptWriter:
    """Lifecycle helper called by workers to emit proof-of-work NodeReceipts."""

    def __init__(self, store: ReceiptStore | None = None) -> None:
        self.store = store or ReceiptStore()

    def _latest_for_run(self, node_id: str, run_id: str) -> NodeReceipt | None:
        for rec in reversed(self.store.read_all(node_id)):
            if rec.run_id == run_id:
                return rec
        return None

    def scheduled(
        self,
        node_id: str,
        run_id: str,
        trigger: str,
        expected_every: float | None = None,
        inputs_fingerprint: str | None = None,
        reason: str | None = None,
    ) -> NodeReceipt:
        return self.store.append(
            NodeReceipt(
                node_id=node_id,
                run_id=run_id,
                trigger=trigger,
                state="SCHEDULED",
                expected_every=expected_every,
                inputs_fingerprint=inputs_fingerprint,
                stage="scheduled",
                progress=0.0,
                reason=reason or "Scheduled",
            )
        )

    def start(
        self,
        node_id: str,
        run_id: str,
        trigger: str,
        expected_every: float | None = None,
        inputs_fingerprint: str | None = None,
        stage: str = "started",
        reason: str | None = None,
        outputs: dict[str, Any] | None = None,
    ) -> NodeReceipt:
        now = utc_now_iso()
        return self.store.append(
            NodeReceipt(
                node_id=node_id,
                run_id=run_id,
                trigger=trigger,
                state="RUNNING",
                started_at=now,
                last_heartbeat=now,
                expected_every=expected_every,
                inputs_fingerprint=inputs_fingerprint,
                outputs=dict(outputs or {}),
                stage=stage,
                progress=0.0,
                reason=reason or "Running",
            )
        )

    def heartbeat(
        self,
        node_id: str,
        run_id: str,
        stage: str | None = None,
        progress: float | None = None,
        outputs: dict[str, Any] | None = None,
        reason: str | None = None,
    ) -> NodeReceipt:
        prev = self._latest_for_run(node_id, run_id)
        now = utc_now_iso()
        return self.store.append(
            NodeReceipt(
                node_id=node_id,
                run_id=run_id,
                trigger=prev.trigger if prev else "heartbeat",
                state="RUNNING",
                started_at=prev.started_at if prev else now,
                last_heartbeat=now,
                expected_every=prev.expected_every if prev else None,
                inputs_fingerprint=prev.inputs_fingerprint if prev else None,
                outputs=dict(outputs if outputs is not None else (prev.outputs if prev else {})),
                stage=stage if stage is not None else (prev.stage if prev else "running"),
                progress=progress if progress is not None else (prev.progress if prev else None),
                reason=reason if reason is not None else (prev.reason if prev else "Heartbeat"),
            )
        )

    def progress(
        self,
        node_id: str,
        run_id: str,
        stage: str,
        progress: float,
        outputs: dict[str, Any] | None = None,
        reason: str | None = None,
    ) -> NodeReceipt:
        return self.heartbeat(
            node_id=node_id,
            run_id=run_id,
            stage=stage,
            progress=progress,
            outputs=outputs,
            reason=reason,
        )

    def finish(
        self,
        node_id: str,
        run_id: str,
        state: str = "SUCCEEDED",
        outputs: dict[str, Any] | None = None,
        stage: str = "completed",
        progress: float = 1.0,
        reason: str | None = None,
        trigger: str | None = None,
        expected_every: float | None = None,
        inputs_fingerprint: str | None = None,
    ) -> NodeReceipt:
        if state not in ("SUCCEEDED", "SKIPPED"):
            raise ValueError(f"finish() requires SUCCEEDED or SKIPPED, got {state!r}")
        prev = self._latest_for_run(node_id, run_id)
        now = utc_now_iso()
        return self.store.append(
            NodeReceipt(
                node_id=node_id,
                run_id=run_id,
                trigger=trigger or (prev.trigger if prev else "unknown"),
                state=state,
                started_at=prev.started_at if prev else now,
                finished_at=now,
                last_heartbeat=now,
                expected_every=expected_every if expected_every is not None else (prev.expected_every if prev else None),
                inputs_fingerprint=inputs_fingerprint if inputs_fingerprint is not None else (prev.inputs_fingerprint if prev else None),
                outputs=dict(outputs if outputs is not None else (prev.outputs if prev else {})),
                stage=stage,
                progress=progress,
                reason=reason or ("Completed" if state == "SUCCEEDED" else "Skipped"),
            )
        )

    def fail(
        self,
        node_id: str,
        run_id: str,
        error: str,
        stage: str = "failed",
        outputs: dict[str, Any] | None = None,
        reason: str | None = None,
        trigger: str | None = None,
        expected_every: float | None = None,
        inputs_fingerprint: str | None = None,
    ) -> NodeReceipt:
        prev = self._latest_for_run(node_id, run_id)
        now = utc_now_iso()
        return self.store.append(
            NodeReceipt(
                node_id=node_id,
                run_id=run_id,
                trigger=trigger or (prev.trigger if prev else "unknown"),
                state="FAILED",
                started_at=prev.started_at if prev else now,
                finished_at=now,
                last_heartbeat=now,
                expected_every=expected_every if expected_every is not None else (prev.expected_every if prev else None),
                inputs_fingerprint=inputs_fingerprint if inputs_fingerprint is not None else (prev.inputs_fingerprint if prev else None),
                outputs=dict(outputs if outputs is not None else (prev.outputs if prev else {})),
                stage=stage,
                progress=prev.progress if prev else None,
                reason=reason or f"Failed: {error}",
                error=str(error),
            )
        )


class ReceiptReader:
    """Computes effective node state from append-only receipts."""

    def __init__(
        self,
        store: ReceiptStore | None = None,
        heartbeat_multiplier: float = DEFAULT_HEARTBEAT_MULTIPLIER,
    ) -> None:
        self.store = store or ReceiptStore()
        self.heartbeat_multiplier = float(heartbeat_multiplier)

    @staticmethod
    def not_instrumented(
        node_id: str,
        reason: str = "Worker not instrumented with NodeReceipt",
    ) -> EffectiveNodeStatus:
        return EffectiveNodeStatus(
            node_id=node_id,
            effective_state="NOT_INSTRUMENTED",
            raw_state=None,
            run_id=None,
            trigger=None,
            started_at=None,
            finished_at=None,
            last_heartbeat=None,
            expected_every=None,
            inputs_fingerprint=None,
            outputs={},
            stage=None,
            progress=None,
            reason=reason,
            error=None,
            integrity_ok=True,
            duration_seconds=None,
            instrumented=False,
        )

    @staticmethod
    def not_implemented(
        node_id: str,
        reason: str = "Feature not implemented",
    ) -> EffectiveNodeStatus:
        return EffectiveNodeStatus(
            node_id=node_id,
            effective_state="NOT_IMPLEMENTED",
            raw_state=None,
            run_id=None,
            trigger=None,
            started_at=None,
            finished_at=None,
            last_heartbeat=None,
            expected_every=None,
            inputs_fingerprint=None,
            outputs={},
            stage=None,
            progress=None,
            reason=reason,
            error=None,
            integrity_ok=True,
            duration_seconds=None,
            instrumented=False,
        )

    def effective_status(
        self,
        node_id: str,
        now: datetime | None = None,
        expected_every_override: float | None = None,
        is_trading_day: bool | None = None,
    ) -> EffectiveNodeStatus:
        ref_now = (now or utc_now()).astimezone(timezone.utc)
        latest, integrity_err = self.store.latest(node_id)
        if integrity_err is not None:
            return EffectiveNodeStatus(
                node_id=node_id,
                effective_state="FAILED",
                raw_state=latest.state if latest else None,
                run_id=latest.run_id if latest else None,
                trigger=latest.trigger if latest else None,
                started_at=latest.started_at if latest else None,
                finished_at=latest.finished_at if latest else None,
                last_heartbeat=latest.last_heartbeat if latest else None,
                expected_every=latest.expected_every if latest else expected_every_override,
                inputs_fingerprint=latest.inputs_fingerprint if latest else None,
                outputs=dict(latest.outputs) if latest else {},
                stage="integrity_error",
                progress=latest.progress if latest else None,
                reason=f"Receipt store integrity failure: {integrity_err}",
                error=integrity_err,
                integrity_ok=False,
                duration_seconds=None,
                instrumented=True,
                writer=dict(latest.writer) if latest else {},
            )

        if latest is None:
            non_trading_idle = (node_id in TRADING_DAY_ONLY_NODES) and (is_trading_day is False)
            return EffectiveNodeStatus(
                node_id=node_id,
                effective_state="IDLE" if non_trading_idle else "SCHEDULED",
                raw_state=None,
                run_id=None,
                trigger=None,
                started_at=None,
                finished_at=None,
                last_heartbeat=None,
                expected_every=expected_every_override,
                inputs_fingerprint=None,
                outputs={},
                stage="non_trading_day" if non_trading_idle else "awaiting_receipt",
                progress=0.0,
                reason=(
                    "Not expected today (non-trading day per NSETradingCalendar)"
                    if non_trading_idle
                    else "No receipt recorded yet (never green from clock alone)"
                ),
                error=None,
                integrity_ok=True,
                duration_seconds=None,
                instrumented=True,
            )

        expected_every = (
            expected_every_override
            if expected_every_override is not None
            else latest.expected_every
        )
        effective_state = latest.state
        reason = latest.reason

        started_dt = parse_iso_ts(latest.started_at)
        finished_dt = parse_iso_ts(latest.finished_at)
        hb_dt = parse_iso_ts(latest.last_heartbeat) or started_dt or parse_iso_ts(latest.recorded_at)

        duration_seconds: float | None = None
        if started_dt is not None:
            end_dt = finished_dt if finished_dt is not None else ref_now
            duration_seconds = max(0.0, (end_dt - started_dt).total_seconds())

        if latest.state == "RUNNING" and expected_every and expected_every > 0 and hb_dt is not None:
            hb_age = (ref_now - hb_dt).total_seconds()
            if hb_age > self.heartbeat_multiplier * expected_every:
                effective_state = "STALE"
                reason = (
                    f"Heartbeat timeout: {int(hb_age)}s since last heartbeat "
                    f"(>{self.heartbeat_multiplier:g}x expected {expected_every:g}s)"
                )
        elif latest.state in ("SUCCEEDED", "SKIPPED", "SCHEDULED") and expected_every and expected_every > 0:
            ref_dt = finished_dt or hb_dt or parse_iso_ts(latest.recorded_at)
            if ref_dt is not None:
                age = (ref_now - ref_dt).total_seconds()
                if age > expected_every:
                    effective_state = "STALE"
                    reason = (
                        f"Expected run missed: {int(age)}s elapsed "
                        f"(expected every {expected_every:g}s)"
                    )

        if (node_id in TRADING_DAY_ONLY_NODES) and (is_trading_day is False):
            if effective_state != "FAILED":
                effective_state = "IDLE"
                reason = "Not expected today (non-trading day per NSETradingCalendar)"

        return EffectiveNodeStatus(
            node_id=node_id,
            effective_state=effective_state,
            raw_state=latest.state,
            run_id=latest.run_id,
            trigger=latest.trigger,
            started_at=latest.started_at,
            finished_at=latest.finished_at,
            last_heartbeat=latest.last_heartbeat,
            expected_every=expected_every,
            inputs_fingerprint=latest.inputs_fingerprint,
            outputs=dict(latest.outputs),
            stage=latest.stage,
            progress=latest.progress,
            reason=reason,
            error=latest.error,
            integrity_ok=True,
            duration_seconds=duration_seconds,
            instrumented=True,
            writer=dict(latest.writer or {}),
        )
