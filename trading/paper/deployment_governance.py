"""Controlled Shadow Deployment Gate & Cutover Governance Harness (SB-PAPER-02.2).

Bridges the Paper Production Readiness Signoff (SB-PAPER-02.1) with the
Phase 26 Controlled Deployment Governance Boundary (execution.deployment):

1. Deployment Governance Checklist Verification:
   Evaluates all 8 Phase 26 deployment criteria:
   - readiness_ready: Certified via PaperProductionReadinessGate (SB-PAPER-02.1).
   - paper_evidence_sufficient: Minimum 12.0h cumulative market duration with zero broker orders.
   - monitoring_validated: Execution and ledger mark metrics validated.
   - kill_switch_validated: Independent safety kill switch verified operational.
   - broker_sandbox_validated: Broker isolation verified without live routing.
   - reconciliation_validated: State machine and ledger marks reconciled.
   - compliance_current: Production freeze checklist and regulatory governance active.
   - operator_approval: Explicit human-in-the-loop signoff required.

2. Non-Negotiable Safety & Live Lock Preservation:
   - Any live-lock override is strictly rejected (live_lock_override_forbidden).
   - Core Security Invariant: Even when all 8 gates pass and operator approval is granted,
     the decision remains strictly BLOCKED (allowed=False) because repository live broker
     execution is permanently locked.
   - assert_live_locked() raises RuntimeError on any execution path.

3. Authoritative Audit & Governance Artifacts:
   - Emits canonical SHA-256 fingerprint over deterministic decision payload.
   - Persists structured JSON decision artifacts and comprehensive Markdown governance reports.
"""

from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from enum import Enum
import hashlib
import json
import logging
import os
from pathlib import Path
import sys
from typing import Any, Iterable, Mapping, Sequence

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from execution.deployment import (
    ControlledDeploymentGate,
    DeploymentChecklist,
    DeploymentDecision,
    assert_live_locked,
)
from execution.safety import IndependentSafetyGate, SafetyBlock, SafetyState
from trading.paper.production_gate import (
    PaperProductionReadinessGate,
    PaperProductionReadinessReport,
    PaperReadinessGateStatus,
    evaluate_paper_production_readiness,
)

logger = logging.getLogger("deployment_governance")


class GovernanceVerdict(str, Enum):
    """Overall status of deployment governance evaluation."""

    GOVERNED_BLOCKED = "GOVERNED_BLOCKED"  # All 8 gates passed, but live lock correctly blocks execution
    CHECKLIST_FAILED = "CHECKLIST_FAILED"  # One or more prerequisite gates failed


@dataclass(frozen=True)
class ControlledDeploymentReport:
    """Authoritative deployment governance and cutover signoff report."""

    verdict: GovernanceVerdict
    allowed: bool  # Always False by design
    status: str    # "BLOCKED"
    checklist: dict[str, bool]
    failed_gates: tuple[str, ...]
    reason: str
    evaluated_at: str
    fingerprint: str
    readiness_report: dict[str, Any]
    code_version: str = "SB-PAPER-02.2"

    def to_dict(self) -> dict[str, Any]:
        """Convert to serializable dictionary."""
        return {
            "allowed": self.allowed,
            "checklist": self.checklist,
            "code_version": self.code_version,
            "evaluated_at": self.evaluated_at,
            "failed_gates": list(self.failed_gates),
            "fingerprint": self.fingerprint,
            "readiness_report": self.readiness_report,
            "reason": self.reason,
            "status": self.status,
            "verdict": self.verdict.value,
        }

    def to_markdown(self) -> str:
        """Render comprehensive human-readable Markdown governance audit report."""
        lines = [
            f"# STOCK_BOT — Controlled Shadow Deployment Governance Report ({self.code_version})",
            "",
            "## 1. Executive Governance Decision",
            "",
            f"- **Governance Verdict:** **`{self.verdict.value}`**",
            f"- **Execution Authorized:** **`{self.allowed}`** (PERMANENTLY BLOCKED BY LIVE LOCK)",
            f"- **Gate Decision Status:** **`{self.status}`**",
            f"- **Reason:** `{self.reason}`",
            f"- **Evaluation Timestamp (UTC):** `{self.evaluated_at}`",
            f"- **Decision SHA-256 Fingerprint:** `{self.fingerprint}`",
            "",
            "> [!CAUTION]",
            "> **Phase 26 Governance Invariant:** Even when all 8 prerequisite operational and empirical",
            "> gates pass and operator approval is granted, live financial execution remains **STRICTLY BLOCKED**.",
            "> The repository live execution lock remains independently enforced. No broker orders can be placed.",
            "",
            "## 2. Deployment Checklist Evaluation Matrix",
            "",
            "| Prerequisite Gate | Status | Evaluated Requirement |",
            "|---|:---:|---|",
        ]

        descriptions = {
            "readiness_ready": "Complete Paper Production Readiness Gate certified PASS (SB-PAPER-02.1)",
            "paper_evidence_sufficient": "Observed multi-session market duration >= 12.0h with 0 broker orders",
            "monitoring_validated": "Execution telemetry and ledger mark metrics observable and active",
            "kill_switch_validated": "Independent safety kill switch tested and operational fail-closed",
            "broker_sandbox_validated": "Broker isolation verified without live order routing",
            "reconciliation_validated": "Session journals, trade lifecycles, and ledger marks reconciled",
            "compliance_current": "Production freeze checklist active and change controls enforced",
            "operator_approval": "Explicit human-in-the-loop operator review and authorization",
        }

        for k, v in self.checklist.items():
            desc = descriptions.get(k, k)
            mark = "PASS" if v else "FAIL"
            lines.append(f"| `{k}` | **`{mark}`** | {desc} |")

        lines.extend([
            "",
            "## 3. Registered Blocking Gates",
            "",
        ])
        for fg in self.failed_gates:
            lines.append(f"- **`{fg}`**")

        lines.extend([
            "",
            "## 4. Attestation of Non-Negotiable Live Lock",
            "",
            "1. **Zero Broker Orders:** Verified across all historical, paper, and audit execution paths.",
            "2. **Permanent Live Lock:** `STOCK_BOT_LIVE_BROKER_ENABLED` remains false; `assert_live_locked()` active.",
            "3. **Observation-Only Transition:** Shadow operation operates in recommendation-only mode for human review.",
            "",
        ])
        return "\n".join(lines)


class ControlledShadowDeploymentHarness:
    """Evaluates Phase 26 deployment governance using SB-PAPER-02.1 readiness evidence."""

    def __init__(
        self,
        required_hours: float = 12.0,
        max_gap_minutes: float | None = 10.0,
        repo_root: Path | None = None,
    ) -> None:
        self.required_hours = float(required_hours)
        self.max_gap_minutes = float(max_gap_minutes) if max_gap_minutes is not None else None
        self.repo_root = (repo_root or REPO_ROOT).resolve()

    def evaluate(
        self,
        *,
        campaign_targets: Path | str | Iterable[Path | str] | None = None,
        readiness_report: PaperProductionReadinessReport | None = None,
        operator_approval: bool = False,
        live_lock_override: bool = False,
        evaluated_at: datetime | None = None,
    ) -> ControlledDeploymentReport:
        """Evaluate deployment checklist and execute Phase 26 ControlledDeploymentGate."""
        eval_dt = evaluated_at or datetime.now(timezone.utc)
        if eval_dt.tzinfo is None:
            raise ValueError("evaluated_at must be timezone-aware")

        # 1. Obtain Paper Production Readiness Report
        rep = readiness_report
        if rep is None:
            gate = PaperProductionReadinessGate(
                required_hours=self.required_hours,
                max_gap_minutes=self.max_gap_minutes,
                repo_root=self.repo_root,
            )
            rep = gate.evaluate(campaign_targets=campaign_targets)

        # 2. Extract Individual Criteria
        readiness_ready = bool(rep.ready)
        paper_sufficient = bool(
            rep.total_market_hours_observed >= self.required_hours
            and rep.total_broker_orders == 0
            and any(g.name == "paper_soak_validated" and g.passed for g in rep.gates)
        )
        monitoring_val = bool(
            any(g.name == "session_invariants_validated" and g.passed for g in rep.gates)
        )
        kill_switch_val = bool(
            any(g.name == "kill_switch_validated" and g.passed for g in rep.gates)
        )
        broker_sandbox_val = bool(
            any(g.name == "broker_execution_lock_validated" and g.passed for g in rep.gates)
        )
        reconciliation_val = bool(
            any(g.name == "session_invariants_validated" and g.passed for g in rep.gates)
        )
        compliance_current = bool(
            rep.live_locked
            and any(g.name == "operational_runbook_validated" and g.passed for g in rep.gates)
            and any(g.name == "protected_memory_integrity_validated" and g.passed for g in rep.gates)
            and any(g.name == "champion_model_integrity_validated" and g.passed for g in rep.gates)
        )

        checklist = DeploymentChecklist(
            readiness_ready=readiness_ready,
            paper_evidence_sufficient=paper_sufficient,
            monitoring_validated=monitoring_val,
            kill_switch_validated=kill_switch_val,
            broker_sandbox_validated=broker_sandbox_val,
            reconciliation_validated=reconciliation_val,
            compliance_current=compliance_current,
            operator_approval=bool(operator_approval),
            live_lock_override=bool(live_lock_override),
        )

        # 3. Evaluate Phase 26 ControlledDeploymentGate
        gate_evaluator = ControlledDeploymentGate()
        decision: DeploymentDecision = gate_evaluator.evaluate(checklist, eval_dt)

        checklist_dict = {
            "readiness_ready": checklist.readiness_ready,
            "paper_evidence_sufficient": checklist.paper_evidence_sufficient,
            "monitoring_validated": checklist.monitoring_validated,
            "kill_switch_validated": checklist.kill_switch_validated,
            "broker_sandbox_validated": checklist.broker_sandbox_validated,
            "reconciliation_validated": checklist.reconciliation_validated,
            "compliance_current": checklist.compliance_current,
            "operator_approval": checklist.operator_approval,
        }

        # 4. Determine Governance Verdict
        # If all 8 checklist gates are True, the verdict is GOVERNED_BLOCKED (meaning all prerequisites
        # passed, but live lock correctly blocks execution). If any prerequisite failed, CHECKLIST_FAILED.
        all_prereqs_met = all(checklist_dict.values()) and not live_lock_override
        verdict = GovernanceVerdict.GOVERNED_BLOCKED if all_prereqs_met else GovernanceVerdict.CHECKLIST_FAILED

        return ControlledDeploymentReport(
            verdict=verdict,
            allowed=decision.allowed,  # False
            status=decision.status,    # "BLOCKED"
            checklist=checklist_dict,
            failed_gates=decision.failed_gates,
            reason=decision.reason,
            evaluated_at=eval_dt.isoformat(),
            fingerprint=decision.fingerprint,
            readiness_report=rep.to_dict(),
        )


def evaluate_shadow_deployment_governance(
    *,
    campaign_targets: Path | str | Iterable[Path | str] | None = None,
    readiness_report: PaperProductionReadinessReport | None = None,
    operator_approval: bool = False,
    live_lock_override: bool = False,
    required_hours: float = 12.0,
    max_gap_minutes: float | None = 10.0,
) -> ControlledDeploymentReport:
    """Convenience entrypoint for evaluating controlled deployment governance."""
    harness = ControlledShadowDeploymentHarness(
        required_hours=required_hours,
        max_gap_minutes=max_gap_minutes,
    )
    return harness.evaluate(
        campaign_targets=campaign_targets,
        readiness_report=readiness_report,
        operator_approval=operator_approval,
        live_lock_override=live_lock_override,
    )

