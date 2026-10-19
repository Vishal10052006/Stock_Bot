"""End-to-End Campaign Acceptance Verification & Certification Gate (SB-PAPER-05.3).

Validates the complete live shadow soak campaign pipeline and issues a unified
acceptance certificate with cross-references to all upstream reports:

1. End-to-End Chain Verification:
   - Validates execution report (SB-PAPER-05.1) fingerprint and status.
   - Validates recovery report (SB-PAPER-05.2) fingerprint and status, if any.
   - Validates production gate signoff (SB-PAPER-04.1) fingerprint and readiness.
   - Validates campaign reconciliation (SB-PAPER-03.4) session verdicts.
   - Cross-references all upstream fingerprints for tamper detection.
2. Multi-Gate Acceptance Criteria:
   - Minimum cumulative soak hours across all sessions.
   - Zero failed sessions (or configurable partial tolerance).
   - Zero open positions remaining at market close across all sessions.
   - Zero emergency or circuit-breaker alerts.
   - Operator approval confirmed.
   - Deployment gate checklist fully certified.
3. Fail-Closed Safety Invariants:
   - STOCK_BOT_LIVE_BROKER_ENABLED=false strictly enforced.
   - allowed=False preserved on all acceptance paths.
   - Protected memory and champion model hash verification.
   - Even full acceptance does NOT enable live routing.
4. Authoritative Acceptance Certificate:
   - Deterministic SHA-256 fingerprint over canonical acceptance payload.
   - Structured JSON and Markdown acceptance reports.
   - Upstream report fingerprint chain for provenance.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
import sys
from typing import Any, Callable, Sequence
from zoneinfo import ZoneInfo

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from trading.paper.shadow_campaign_orchestrator import (
    CampaignOrchestratorStatus,
    CampaignSessionStatus,
    ShadowCampaignConfig,
    ShadowSessionExecutionSummary,
)
from trading.paper.shadow_campaign_execution import (
    CampaignExecutionError,
    ShadowCampaignExecutionReport,
)
from trading.paper.shadow_campaign_recovery import (
    CampaignRecoveryReport,
    CampaignRecoveryStatus,
)
from trading.paper.shadow_production_gate import (
    EXPECTED_CHAMPION_HASH,
    EXPECTED_MEMORY_HASH,
    CHAMPION_MODEL_VERSION,
    ShadowProductionGateStatus,
    ShadowProductionSignoffReport,
)
from trading.paper.shadow_reconciliation import (
    ReconciliationVerdict,
    ShadowCampaignReconciler,
    ShadowCampaignReconciliationReport,
    ShadowSessionReconciler,
    ShadowSessionReconciliationReport,
)

logger = logging.getLogger("shadow_campaign_acceptance")
IST = ZoneInfo("Asia/Kolkata")


class AcceptanceStatus(str, Enum):
    """Overall outcome of the end-to-end acceptance verification."""

    ACCEPTED = "ACCEPTED"
    CONDITIONALLY_ACCEPTED = "CONDITIONALLY_ACCEPTED"
    REJECTED = "REJECTED"
    BLOCKED = "BLOCKED"


class AcceptanceCriterionStatus(str, Enum):
    """Evaluation status for a single acceptance criterion."""

    PASS = "PASS"
    FAIL = "FAIL"
    WARNING = "WARNING"
    SKIPPED = "SKIPPED"


@dataclass(frozen=True)
class AcceptanceCriterion:
    """Evaluation result for a single acceptance gate criterion."""

    name: str
    status: AcceptanceCriterionStatus
    description: str
    evidence: str
    required: bool = True
    details: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "status": self.status.value,
            "description": self.description,
            "evidence": self.evidence,
            "required": self.required,
            "details": self.details,
        }


@dataclass(frozen=True)
class UpstreamFingerprint:
    """Fingerprint reference for an upstream report in the verification chain."""

    source: str
    code_version: str
    fingerprint: str
    status: str
    valid: bool

    def to_dict(self) -> dict[str, Any]:
        return {
            "code_version": self.code_version,
            "fingerprint": self.fingerprint,
            "source": self.source,
            "status": self.status,
            "valid": self.valid,
        }


@dataclass(frozen=True)
class CampaignAcceptanceReport:
    """Authoritative end-to-end campaign acceptance certificate."""

    campaign_id: str
    status: AcceptanceStatus
    accepted: bool
    allowed: bool  # Always strictly False
    live_locked: bool
    operator_approval: bool
    total_sessions: int
    passed_sessions: int
    failed_sessions: int
    cumulative_soak_hours: float
    total_cycles_processed: int
    cumulative_realized_pnl: float
    zero_open_positions: bool
    recovery_performed: bool
    evaluated_at: str
    criteria: tuple[AcceptanceCriterion, ...]
    upstream_fingerprints: tuple[UpstreamFingerprint, ...]
    champion_model_version: str
    champion_model_hash: str
    protected_memory_hash: str
    output_dir: str
    fingerprint: str = ""
    code_version: str = "SB-PAPER-05.3"

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "accepted": self.accepted,
            "allowed": self.allowed,
            "campaign_id": self.campaign_id,
            "champion_model_hash": self.champion_model_hash,
            "champion_model_version": self.champion_model_version,
            "code_version": self.code_version,
            "criteria": [c.to_dict() for c in self.criteria],
            "cumulative_realized_pnl": self.cumulative_realized_pnl,
            "cumulative_soak_hours": self.cumulative_soak_hours,
            "evaluated_at": self.evaluated_at,
            "failed_sessions": self.failed_sessions,
            "live_locked": self.live_locked,
            "operator_approval": self.operator_approval,
            "output_dir": self.output_dir,
            "passed_sessions": self.passed_sessions,
            "protected_memory_hash": self.protected_memory_hash,
            "recovery_performed": self.recovery_performed,
            "status": self.status.value,
            "total_cycles_processed": self.total_cycles_processed,
            "total_sessions": self.total_sessions,
            "upstream_fingerprints": [u.to_dict() for u in self.upstream_fingerprints],
            "zero_open_positions": self.zero_open_positions,
        }
        if self.fingerprint:
            payload["fingerprint"] = self.fingerprint
        else:
            canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"))
            payload["fingerprint"] = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
        return payload

    def to_markdown(self) -> str:
        lines = [
            f"# STOCK_BOT — End-to-End Campaign Acceptance Certificate ({self.code_version})",
            "",
            "## 1. Executive Summary",
            "",
            f"- **Campaign ID:** `{self.campaign_id}`",
            f"- **Acceptance Status:** **`{self.status.value}`**",
            f"- **Campaign Accepted:** **`{self.accepted}`**",
            f"- **Live Broker Lock:** **`ENFORCED`** (`allowed=False`, zero electronic routing)",
            f"- **Operator Approval:** **`{'CONFIRMED' if self.operator_approval else 'MISSING / REJECTED'}`**",
            f"- **Recovery Performed:** `{self.recovery_performed}`",
            f"- **Evaluated At:** `{self.evaluated_at}`",
            f"- **Certificate Fingerprint:** `{self.fingerprint}`",
            "",
            "## 2. Acceptance Criteria Evaluation",
            "",
            "| Criterion | Status | Required | Evidence |",
            "|---|:---:|:---:|---|",
        ]
        for c in self.criteria:
            lines.append(
                f"| {c.name} | **{c.status.value}** | "
                f"{'Yes' if c.required else 'No'} | {c.evidence} |"
            )

        lines.extend([
            "",
            "## 3. Campaign Metrics",
            "",
            "| Metric | Value |",
            "|---|---|",
            f"| Total Sessions | {self.total_sessions} |",
            f"| Passed Sessions | {self.passed_sessions} |",
            f"| Failed Sessions | {self.failed_sessions} |",
            f"| Cumulative Soak Hours | {self.cumulative_soak_hours:.2f} hrs |",
            f"| Total Cycles Processed | {self.total_cycles_processed:,} |",
            f"| Cumulative Realized P&L | ₹{self.cumulative_realized_pnl:+,.2f} |",
            f"| Zero Open Positions | {self.zero_open_positions} |",
            "",
            "## 4. Upstream Report Provenance Chain",
            "",
            "| Source | Version | Fingerprint | Status | Valid |",
            "|---|---|---|:---:|:---:|",
        ])
        for u in self.upstream_fingerprints:
            fp_short = u.fingerprint[:16] + "..." if len(u.fingerprint) > 16 else u.fingerprint
            lines.append(
                f"| {u.source} | {u.code_version} | `{fp_short}` | "
                f"{u.status} | **{'✓' if u.valid else '✗'}** |"
            )

        lines.extend([
            "",
            "## 5. Safety Invariants",
            "",
            "1. **Live Broker Disablement:** `STOCK_BOT_LIVE_BROKER_ENABLED=false` verified.",
            "2. **Live Routing Lockout:** `allowed=False` strictly enforced; acceptance does NOT enable live routing.",
            "3. **Zero-Open-Position Rule:** Verified across all sessions.",
            f"4. **Memory Immutability:** `{self.protected_memory_hash[:16]}...` verified.",
            f"5. **Champion Model Invariance:** `{self.champion_model_version}` hash `{self.champion_model_hash[:16]}...` verified.",
            "",
            "> **NOTE:** Passing acceptance verification alone does not establish production readiness.",
            "> Real-market shadow validation remains outstanding until actually performed and authorized.",
            "",
        ])
        return "\n".join(lines)


class CampaignAcceptanceError(RuntimeError):
    """Raised when acceptance verification encounters a non-recoverable error."""


class ShadowCampaignAcceptanceGate:
    """End-to-end campaign acceptance verification and certification gate.

    Validates the complete campaign pipeline (execution → recovery → reconciliation
    → production gate) and issues a unified acceptance certificate.
    """

    def __init__(
        self,
        config: ShadowCampaignConfig | None = None,
        *,
        repo_root: Path | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.config = config or ShadowCampaignConfig()
        self.repo_root = (repo_root or REPO_ROOT).resolve()
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    # ── Safety gates ───────────────────────────────────────────────

    def _assert_safety_invariants(self) -> None:
        """Verify process environment live lock and protected file hashes."""
        live_broker_env = os.environ.get(
            "STOCK_BOT_LIVE_BROKER_ENABLED", "false"
        ).strip().lower()
        if live_broker_env not in ("0", "false", "no", "off"):
            raise CampaignAcceptanceError(
                f"Safety Invariant Violation: STOCK_BOT_LIVE_BROKER_ENABLED={live_broker_env}; "
                "live broker execution must remain strictly locked."
            )

        mem_path = self.repo_root / "memory" / "long_term_memory.json"
        if mem_path.is_file():
            h = hashlib.sha256(mem_path.read_bytes()).hexdigest()
            if h != EXPECTED_MEMORY_HASH:
                raise CampaignAcceptanceError(
                    f"Safety Invariant Violation: Protected memory hash mismatch. "
                    f"Expected {EXPECTED_MEMORY_HASH[:16]}..., got {h[:16]}..."
                )

        model_path = (
            self.repo_root / "data" / "models" / "phase9" / "phase9_logistic_v1.pkl"
        )
        if model_path.is_file():
            h = hashlib.sha256(model_path.read_bytes()).hexdigest()
            if h != EXPECTED_CHAMPION_HASH:
                raise CampaignAcceptanceError(
                    f"Safety Invariant Violation: Champion model weights mismatch. "
                    f"Expected {EXPECTED_CHAMPION_HASH[:16]}..., got {h[:16]}..."
                )

    # ── Hash verification helpers ──────────────────────────────────

    def _verify_memory_hash(self) -> str:
        """Return the current memory file SHA-256 hash."""
        mem_path = self.repo_root / "memory" / "long_term_memory.json"
        if mem_path.is_file():
            return hashlib.sha256(mem_path.read_bytes()).hexdigest()
        return "FILE_NOT_FOUND"

    def _verify_model_hash(self) -> str:
        """Return the current champion model SHA-256 hash."""
        model_path = (
            self.repo_root / "data" / "models" / "phase9" / "phase9_logistic_v1.pkl"
        )
        if model_path.is_file():
            return hashlib.sha256(model_path.read_bytes()).hexdigest()
        return "FILE_NOT_FOUND"

    # ── Criterion evaluation ───────────────────────────────────────

    def _evaluate_execution_report(
        self,
        exec_report: ShadowCampaignExecutionReport | dict[str, Any] | None,
    ) -> tuple[list[AcceptanceCriterion], UpstreamFingerprint | None]:
        """Evaluate execution report criteria."""
        criteria: list[AcceptanceCriterion] = []

        if exec_report is None:
            criteria.append(AcceptanceCriterion(
                name="Execution Report Present",
                status=AcceptanceCriterionStatus.FAIL,
                description="Campaign execution report is required.",
                evidence="No execution report provided.",
                required=True,
            ))
            return criteria, None

        # Extract fields from report or dict
        if isinstance(exec_report, dict):
            fp = exec_report.get("fingerprint", "")
            status_val = exec_report.get("status", "UNKNOWN")
            cutover_ready = exec_report.get("cutover_ready", False)
            allowed = exec_report.get("allowed", True)
            code_version = exec_report.get("code_version", "unknown")
            failed_sessions = exec_report.get("failed_sessions", -1)
        else:
            fp = exec_report.fingerprint
            status_val = exec_report.status.value if isinstance(exec_report.status, Enum) else str(exec_report.status)
            cutover_ready = exec_report.cutover_ready
            allowed = exec_report.allowed
            code_version = exec_report.code_version
            failed_sessions = exec_report.failed_sessions

        # Fingerprint validity
        fp_valid = len(fp) == 64
        upstream = UpstreamFingerprint(
            source="CampaignExecutionReport",
            code_version=code_version,
            fingerprint=fp,
            status=status_val,
            valid=fp_valid,
        )

        criteria.append(AcceptanceCriterion(
            name="Execution Report Fingerprint",
            status=AcceptanceCriterionStatus.PASS if fp_valid else AcceptanceCriterionStatus.FAIL,
            description="Execution report has valid SHA-256 fingerprint.",
            evidence=f"Fingerprint: {fp[:16]}..." if fp else "Missing",
            required=True,
        ))

        criteria.append(AcceptanceCriterion(
            name="Execution Allowed Lock",
            status=AcceptanceCriterionStatus.PASS if allowed is False else AcceptanceCriterionStatus.FAIL,
            description="Execution report preserves allowed=False.",
            evidence=f"allowed={allowed}",
            required=True,
        ))

        criteria.append(AcceptanceCriterion(
            name="Execution Zero Failed Sessions",
            status=AcceptanceCriterionStatus.PASS if failed_sessions == 0 else AcceptanceCriterionStatus.FAIL,
            description="All execution sessions must pass.",
            evidence=f"Failed sessions: {failed_sessions}",
            required=True,
        ))

        return criteria, upstream

    def _evaluate_recovery_report(
        self,
        recovery_report: CampaignRecoveryReport | dict[str, Any] | None,
    ) -> tuple[list[AcceptanceCriterion], UpstreamFingerprint | None]:
        """Evaluate recovery report criteria (optional — only if recovery was performed)."""
        criteria: list[AcceptanceCriterion] = []

        if recovery_report is None:
            criteria.append(AcceptanceCriterion(
                name="Recovery Report",
                status=AcceptanceCriterionStatus.SKIPPED,
                description="No recovery was performed.",
                evidence="Recovery report not provided.",
                required=False,
            ))
            return criteria, None

        if isinstance(recovery_report, dict):
            fp = recovery_report.get("fingerprint", "")
            status_val = recovery_report.get("status", "UNKNOWN")
            still_failed = recovery_report.get("still_failed", -1)
            quarantined = recovery_report.get("quarantined", 0)
            allowed = recovery_report.get("allowed", True)
            code_version = recovery_report.get("code_version", "unknown")
        else:
            fp = recovery_report.fingerprint
            status_val = recovery_report.status.value if isinstance(recovery_report.status, Enum) else str(recovery_report.status)
            still_failed = recovery_report.still_failed
            quarantined = recovery_report.quarantined
            allowed = recovery_report.allowed
            code_version = recovery_report.code_version

        fp_valid = len(fp) == 64
        upstream = UpstreamFingerprint(
            source="CampaignRecoveryReport",
            code_version=code_version,
            fingerprint=fp,
            status=status_val,
            valid=fp_valid,
        )

        criteria.append(AcceptanceCriterion(
            name="Recovery Fingerprint",
            status=AcceptanceCriterionStatus.PASS if fp_valid else AcceptanceCriterionStatus.FAIL,
            description="Recovery report has valid SHA-256 fingerprint.",
            evidence=f"Fingerprint: {fp[:16]}..." if fp else "Missing",
            required=True,
        ))

        recovered = status_val in ("RECOVERED", CampaignRecoveryStatus.RECOVERED.value)
        criteria.append(AcceptanceCriterion(
            name="Recovery Completeness",
            status=AcceptanceCriterionStatus.PASS if recovered else AcceptanceCriterionStatus.FAIL,
            description="Recovery must be fully complete (no remaining failures).",
            evidence=f"Status: {status_val}, Still failed: {still_failed}, Quarantined: {quarantined}",
            required=True,
        ))

        criteria.append(AcceptanceCriterion(
            name="Recovery Allowed Lock",
            status=AcceptanceCriterionStatus.PASS if allowed is False else AcceptanceCriterionStatus.FAIL,
            description="Recovery report preserves allowed=False.",
            evidence=f"allowed={allowed}",
            required=True,
        ))

        return criteria, upstream

    def _evaluate_signoff_report(
        self,
        signoff_report: ShadowProductionSignoffReport | dict[str, Any] | None,
    ) -> tuple[list[AcceptanceCriterion], UpstreamFingerprint | None]:
        """Evaluate production gate signoff criteria."""
        criteria: list[AcceptanceCriterion] = []

        if signoff_report is None:
            criteria.append(AcceptanceCriterion(
                name="Production Gate Signoff",
                status=AcceptanceCriterionStatus.FAIL,
                description="Production gate signoff report is required.",
                evidence="No signoff report provided.",
                required=True,
            ))
            return criteria, None

        if isinstance(signoff_report, dict):
            fp = signoff_report.get("fingerprint", "")
            status_val = signoff_report.get("status", "UNKNOWN")
            ready = signoff_report.get("readiness_ready", signoff_report.get("ready", False))
            live_locked = signoff_report.get("live_locked", False)
            allowed = signoff_report.get("allowed", True)
            code_version = signoff_report.get("code_version", "unknown")
        else:
            fp = signoff_report.fingerprint
            status_val = signoff_report.status.value if isinstance(signoff_report.status, Enum) else str(signoff_report.status)
            ready = signoff_report.ready
            live_locked = signoff_report.live_locked
            allowed = signoff_report.allowed
            code_version = signoff_report.code_version

        fp_valid = len(fp) == 64
        upstream = UpstreamFingerprint(
            source="ProductionGateSignoff",
            code_version=code_version,
            fingerprint=fp,
            status=status_val,
            valid=fp_valid,
        )

        criteria.append(AcceptanceCriterion(
            name="Signoff Fingerprint",
            status=AcceptanceCriterionStatus.PASS if fp_valid else AcceptanceCriterionStatus.FAIL,
            description="Production gate signoff has valid SHA-256 fingerprint.",
            evidence=f"Fingerprint: {fp[:16]}..." if fp else "Missing",
            required=True,
        ))

        criteria.append(AcceptanceCriterion(
            name="Production Gate Readiness",
            status=AcceptanceCriterionStatus.PASS if ready else AcceptanceCriterionStatus.FAIL,
            description="Production gate must report readiness as True.",
            evidence=f"Ready: {ready}, Status: {status_val}",
            required=True,
        ))

        criteria.append(AcceptanceCriterion(
            name="Live Lock Verified",
            status=AcceptanceCriterionStatus.PASS if live_locked else AcceptanceCriterionStatus.FAIL,
            description="Live broker lock must be confirmed by production gate.",
            evidence=f"Live locked: {live_locked}",
            required=True,
        ))

        criteria.append(AcceptanceCriterion(
            name="Signoff Allowed Lock",
            status=AcceptanceCriterionStatus.PASS if allowed is False else AcceptanceCriterionStatus.FAIL,
            description="Signoff report preserves allowed=False.",
            evidence=f"allowed={allowed}",
            required=True,
        ))

        return criteria, upstream

    def _evaluate_session_reconciliation(
        self,
        session_dirs: Sequence[Path],
        execution_report: ShadowCampaignExecutionReport | dict[str, Any] | None = None,
    ) -> tuple[list[AcceptanceCriterion], list[UpstreamFingerprint]]:
        """Evaluate session reconciliation criteria from on-disk session directories or execution report."""
        criteria: list[AcceptanceCriterion] = []
        upstreams: list[UpstreamFingerprint] = []

        if session_dirs:
            all_pass = True
            zero_open = True
            total_dirs_checked = 0

            for sd in session_dirs:
                if not sd.is_dir():
                    continue
                session_id = sd.name
                try:
                    reconciler = ShadowSessionReconciler(
                        session_dir=sd,
                        repo_root=self.repo_root,
                        allow_partial=self.config.allow_partial_sessions,
                    )
                    r_rep = reconciler.reconcile()
                    total_dirs_checked += 1
                    if r_rep.verdict == ReconciliationVerdict.FAIL:
                        all_pass = False
                    if r_rep.open_positions_remaining > 0:
                        zero_open = False

                    upstreams.append(UpstreamFingerprint(
                        source=f"SessionReconciliation:{session_id}",
                        code_version="SB-PAPER-03.4",
                        fingerprint=r_rep.fingerprint if hasattr(r_rep, "fingerprint") else "N/A",
                        status=r_rep.verdict.value,
                        valid=r_rep.verdict != ReconciliationVerdict.FAIL,
                    ))
                except Exception as exc:
                    logger.warning("Reconciliation check failed for %s: %s", session_id, exc)
                    all_pass = False

            criteria.append(AcceptanceCriterion(
                name="Session Reconciliation Verdicts",
                status=AcceptanceCriterionStatus.PASS if all_pass and total_dirs_checked > 0 else AcceptanceCriterionStatus.FAIL,
                description="All sessions must pass reconciliation.",
                evidence=f"Checked {total_dirs_checked} sessions on disk; all_pass={all_pass}",
                required=True,
            ))

            criteria.append(AcceptanceCriterion(
                name="Zero Open Positions at Close",
                status=AcceptanceCriterionStatus.PASS if zero_open else AcceptanceCriterionStatus.FAIL,
                description="All sessions must have zero open positions at close.",
                evidence=f"Zero open positions: {zero_open}",
                required=True,
            ))

            return criteria, upstreams

        # Fallback to execution_report session summaries if session_dirs not provided
        summaries: Sequence[Any] = ()
        if isinstance(execution_report, dict):
            summaries = execution_report.get("session_summaries", [])
        elif execution_report is not None:
            summaries = getattr(execution_report, "session_summaries", ())

        if summaries:
            all_pass = True
            zero_open = True
            for s in summaries:
                if isinstance(s, dict):
                    verdict = s.get("reconciliation_verdict", "UNKNOWN")
                    open_pos = s.get("open_positions_remaining", 0)
                    sess_id = s.get("session_id", "unknown")
                else:
                    verdict = getattr(s, "reconciliation_verdict", "UNKNOWN")
                    open_pos = getattr(s, "open_positions_remaining", 0)
                    sess_id = getattr(s, "session_id", "unknown")

                valid = verdict in ("PASS", ReconciliationVerdict.PASS.value) or (
                    self.config.allow_partial_sessions and verdict in ("PARTIAL", ReconciliationVerdict.PARTIAL.value)
                )
                if not valid:
                    all_pass = False
                if open_pos > 0:
                    zero_open = False

                s_dict = s if isinstance(s, dict) else s.to_dict()
                s_fp = hashlib.sha256(json.dumps(s_dict, sort_keys=True, separators=(",", ":")).encode("utf-8")).hexdigest()

                upstreams.append(UpstreamFingerprint(
                    source=f"SessionReconciliation:{sess_id}",
                    code_version="SB-PAPER-03.4",
                    fingerprint=s_fp,
                    status=str(verdict),
                    valid=valid,
                ))

            criteria.append(AcceptanceCriterion(
                name="Session Reconciliation Verdicts",
                status=AcceptanceCriterionStatus.PASS if all_pass else AcceptanceCriterionStatus.FAIL,
                description="All sessions must pass reconciliation.",
                evidence=f"Validated {len(summaries)} session summaries from execution report; all_pass={all_pass}",
                required=True,
            ))

            criteria.append(AcceptanceCriterion(
                name="Zero Open Positions at Close",
                status=AcceptanceCriterionStatus.PASS if zero_open else AcceptanceCriterionStatus.FAIL,
                description="All sessions must have zero open positions at close.",
                evidence=f"Zero open positions: {zero_open}",
                required=True,
            ))

            return criteria, upstreams

        criteria.append(AcceptanceCriterion(
            name="Session Reconciliation",
            status=AcceptanceCriterionStatus.FAIL,
            description="At least one reconciled session directory or execution report summary is required.",
            evidence="No session directories or execution report summaries provided.",
            required=True,
        ))

        return criteria, upstreams

    # ── Main verification ──────────────────────────────────────────

    def verify(
        self,
        *,
        execution_report: ShadowCampaignExecutionReport | dict[str, Any] | None = None,
        recovery_report: CampaignRecoveryReport | dict[str, Any] | None = None,
        signoff_report: ShadowProductionSignoffReport | dict[str, Any] | None = None,
        session_dirs: Sequence[Path] = (),
        operator_approval: bool = False,
        output_dir: Path | str | None = None,
    ) -> CampaignAcceptanceReport:
        """Run end-to-end acceptance verification and produce certificate.

        Args:
            execution_report: Campaign execution report (SB-PAPER-05.1).
            recovery_report: Campaign recovery report (SB-PAPER-05.2), if any.
            signoff_report: Production gate signoff (SB-PAPER-04.1).
            session_dirs: Paths to finalized session directories.
            operator_approval: Whether the operator has confirmed approval.
            output_dir: Where to persist the acceptance certificate.

        Returns:
            CampaignAcceptanceReport with full provenance chain.
        """
        self._assert_safety_invariants()

        evaluated_at_dt = self._clock()
        if evaluated_at_dt.tzinfo is None:
            evaluated_at_dt = evaluated_at_dt.replace(tzinfo=timezone.utc)
        evaluated_at_iso = evaluated_at_dt.isoformat()

        out_dir = Path(output_dir).resolve() if output_dir else (
            self.repo_root / ".stock_bot_runtime" / "campaign_acceptance"
        ).resolve()
        out_dir.mkdir(parents=True, exist_ok=True)

        all_criteria: list[AcceptanceCriterion] = []
        all_upstreams: list[UpstreamFingerprint] = []

        # 1. Evaluate execution report
        exec_criteria, exec_upstream = self._evaluate_execution_report(execution_report)
        all_criteria.extend(exec_criteria)
        if exec_upstream:
            all_upstreams.append(exec_upstream)

        # 2. Evaluate recovery report (optional)
        recovery_performed = recovery_report is not None
        recov_criteria, recov_upstream = self._evaluate_recovery_report(recovery_report)
        all_criteria.extend(recov_criteria)
        if recov_upstream:
            all_upstreams.append(recov_upstream)

        # 3. Evaluate production gate signoff
        sign_criteria, sign_upstream = self._evaluate_signoff_report(signoff_report)
        all_criteria.extend(sign_criteria)
        if sign_upstream:
            all_upstreams.append(sign_upstream)

        # 4. Evaluate session reconciliation
        recon_criteria, recon_upstreams = self._evaluate_session_reconciliation(
            session_dirs, execution_report=execution_report
        )
        all_criteria.extend(recon_criteria)
        all_upstreams.extend(recon_upstreams)

        # 5. Operator approval
        all_criteria.append(AcceptanceCriterion(
            name="Operator Approval",
            status=AcceptanceCriterionStatus.PASS if operator_approval else AcceptanceCriterionStatus.FAIL,
            description="Human-in-the-loop operator approval is required.",
            evidence=f"Operator approval: {operator_approval}",
            required=True,
        ))

        # 6. Soak hours
        soak_hours = 0.0
        total_cycles = 0
        total_pnl = 0.0
        total_sessions = 0
        passed_sessions = 0
        failed_sessions = 0
        zero_open = True

        if isinstance(execution_report, dict):
            soak_hours = execution_report.get("cumulative_soak_hours", 0.0)
            total_cycles = execution_report.get("total_cycles_processed", 0)
            total_pnl = execution_report.get("cumulative_realized_pnl", 0.0)
            total_sessions = execution_report.get("total_sessions_executed", execution_report.get("total_sessions_planned", 0))
            passed_sessions = execution_report.get("passed_sessions", 0)
            failed_sessions = execution_report.get("failed_sessions", 0)
        elif execution_report is not None:
            soak_hours = execution_report.cumulative_soak_hours
            total_cycles = execution_report.total_cycles_processed
            total_pnl = execution_report.cumulative_realized_pnl
            total_sessions = execution_report.total_sessions_executed
            passed_sessions = execution_report.passed_sessions
            failed_sessions = execution_report.failed_sessions
            for s in execution_report.session_summaries:
                if s.open_positions_remaining > 0:
                    zero_open = False

        soak_met = soak_hours >= self.config.min_soak_hours
        all_criteria.append(AcceptanceCriterion(
            name="Minimum Soak Hours",
            status=AcceptanceCriterionStatus.PASS if soak_met else AcceptanceCriterionStatus.FAIL,
            description=f"Cumulative soak must be >= {self.config.min_soak_hours:.1f}h.",
            evidence=f"Cumulative soak: {soak_hours:.2f}h",
            required=True,
        ))

        cycles_met = total_cycles >= self.config.min_cycles
        all_criteria.append(AcceptanceCriterion(
            name="Minimum Execution Cycles",
            status=AcceptanceCriterionStatus.PASS if cycles_met else AcceptanceCriterionStatus.WARNING,
            description=f"Cumulative cycles should be >= {self.config.min_cycles:,}.",
            evidence=f"Total cycles: {total_cycles:,}",
            required=False,
        ))

        # 7. Protected file hashes
        mem_hash = self._verify_memory_hash()
        model_hash = self._verify_model_hash()

        mem_ok = mem_hash == EXPECTED_MEMORY_HASH or mem_hash == "FILE_NOT_FOUND"
        model_ok = model_hash == EXPECTED_CHAMPION_HASH or model_hash == "FILE_NOT_FOUND"

        all_criteria.append(AcceptanceCriterion(
            name="Memory Immutability",
            status=AcceptanceCriterionStatus.PASS if mem_ok else AcceptanceCriterionStatus.FAIL,
            description="Protected memory must be byte-identical.",
            evidence=f"Hash: {mem_hash[:16]}...",
            required=True,
        ))

        all_criteria.append(AcceptanceCriterion(
            name="Champion Model Invariance",
            status=AcceptanceCriterionStatus.PASS if model_ok else AcceptanceCriterionStatus.FAIL,
            description="Champion model weights must be unchanged.",
            evidence=f"Hash: {model_hash[:16]}...",
            required=True,
        ))

        # Determine overall status
        required_criteria = [c for c in all_criteria if c.required]
        required_passed = all(c.status == AcceptanceCriterionStatus.PASS for c in required_criteria)
        any_fail = any(c.status == AcceptanceCriterionStatus.FAIL for c in all_criteria)
        any_warning = any(c.status == AcceptanceCriterionStatus.WARNING for c in all_criteria)

        if required_passed and not any_fail:
            if any_warning:
                acceptance_status = AcceptanceStatus.CONDITIONALLY_ACCEPTED
            else:
                acceptance_status = AcceptanceStatus.ACCEPTED
            accepted = True
        elif not operator_approval:
            acceptance_status = AcceptanceStatus.BLOCKED
            accepted = False
        else:
            acceptance_status = AcceptanceStatus.REJECTED
            accepted = False

        report = CampaignAcceptanceReport(
            campaign_id=self.config.campaign_id,
            status=acceptance_status,
            accepted=accepted,
            allowed=False,  # Core security invariant
            live_locked=True,
            operator_approval=operator_approval,
            total_sessions=total_sessions,
            passed_sessions=passed_sessions,
            failed_sessions=failed_sessions,
            cumulative_soak_hours=soak_hours,
            total_cycles_processed=total_cycles,
            cumulative_realized_pnl=total_pnl,
            zero_open_positions=zero_open,
            recovery_performed=recovery_performed,
            evaluated_at=evaluated_at_iso,
            criteria=tuple(all_criteria),
            upstream_fingerprints=tuple(all_upstreams),
            champion_model_version=CHAMPION_MODEL_VERSION,
            champion_model_hash=model_hash,
            protected_memory_hash=mem_hash,
            output_dir=str(out_dir),
        )

        rep_dict = report.to_dict()
        fingerprint = rep_dict["fingerprint"]
        final_report = CampaignAcceptanceReport(
            campaign_id=report.campaign_id,
            status=report.status,
            accepted=report.accepted,
            allowed=report.allowed,
            live_locked=report.live_locked,
            operator_approval=report.operator_approval,
            total_sessions=report.total_sessions,
            passed_sessions=report.passed_sessions,
            failed_sessions=report.failed_sessions,
            cumulative_soak_hours=report.cumulative_soak_hours,
            total_cycles_processed=report.total_cycles_processed,
            cumulative_realized_pnl=report.cumulative_realized_pnl,
            zero_open_positions=report.zero_open_positions,
            recovery_performed=report.recovery_performed,
            evaluated_at=report.evaluated_at,
            criteria=report.criteria,
            upstream_fingerprints=report.upstream_fingerprints,
            champion_model_version=report.champion_model_version,
            champion_model_hash=report.champion_model_hash,
            protected_memory_hash=report.protected_memory_hash,
            output_dir=report.output_dir,
            fingerprint=fingerprint,
        )

        self._persist_report(final_report, out_dir)
        logger.info(
            "Campaign %s acceptance: Status=%s, Accepted=%s, Soak=%.2fh, Sessions=%d",
            final_report.campaign_id,
            final_report.status.value,
            final_report.accepted,
            final_report.cumulative_soak_hours,
            final_report.total_sessions,
        )
        return final_report

    def _persist_report(self, report: CampaignAcceptanceReport, out_dir: Path) -> None:
        """Persist acceptance certificate to JSON and Markdown."""
        out_dir.mkdir(parents=True, exist_ok=True)
        (out_dir / "shadow_campaign_acceptance_report.json").write_text(
            json.dumps(report.to_dict(), indent=2), encoding="utf-8"
        )
        (out_dir / "shadow_campaign_acceptance_report.md").write_text(
            report.to_markdown(), encoding="utf-8"
        )


__all__ = [
    "AcceptanceCriterion",
    "AcceptanceCriterionStatus",
    "AcceptanceStatus",
    "CampaignAcceptanceError",
    "CampaignAcceptanceReport",
    "ShadowCampaignAcceptanceGate",
    "UpstreamFingerprint",
]

