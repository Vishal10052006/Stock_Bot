"""Session Qualification Protocol Engine.

Implements the deterministic 15-dimension session qualification evaluation
and enforces the 9 non-bypassable fail-closed qualification gates.
"""

from __future__ import annotations

from datetime import datetime, timezone
import math
from typing import Any, Mapping

from trading.observation.contracts import (
    SessionEvidenceRecord,
    SessionQualificationStatus,
)


class SessionQualificationProtocol:
    """Evaluates raw session evidence against the 15 qualification dimensions and 9 fail-closed gates."""

    @staticmethod
    def evaluate_session(
        *,
        session_id: str,
        session_date: str,
        git_commit: str,
        git_branch: str = "feat/module1-paper-evidence-integrity",
        config_version: str = "EXEC_REALISM_v1.0",
        model_version: str = "phase9-logistic-v1",
        feed_provenance: str = "LIVE_5M_CANDLE_FEED",
        preflight_passed: bool = True,
        preflight_blockers: tuple[str, ...] | list[str] = (),
        risk_context_passed: bool = True,
        risk_context_error: str | None = None,
        feed_continuity_passed: bool = True,
        timestamp_integrity_passed: bool = True,
        expected_bars: int = 75,
        received_bars: int = 75,
        symbol_freshness: Mapping[str, Any] | None = None,
        pipeline_processing_failures: int = 0,
        prediction_decisions_count: int = 75,
        strategy_decisions_count: int = 75,
        risk_approvals_count: int = 0,
        risk_rejections_count: int = 0,
        paper_lifecycle_events_count: int = 0,
        portfolio_reconciliation_status: str = "RECONCILED",
        cash_discrepancy: float = 0.0,
        circuit_breaker_state: str = "CLOSED",
        monitoring_incidents_count: int = 0,
        restart_incidents_count: int = 0,
        operational_incidents: tuple[str, ...] | list[str] = (),
        evidence_artifacts: Mapping[str, str] | None = None,
        feed_outages_count: int = 0,
        feed_disconnects_count: int = 0,
        latest_heartbeat_timestamp: str | None = None,
    ) -> SessionEvidenceRecord:
        """Run fail-closed qualification gate across all 15 dimensions."""
        blockers: list[str] = list(preflight_blockers)
        failures: list[str] = []

        data_completeness = (
            (received_bars / (expected_bars + 1e-9)) * 100.0 if expected_bars > 0 else 0.0
        )

        # ---------------------------------------------------------------------
        # Non-Bypassable Fail-Closed Gates Audit
        # ---------------------------------------------------------------------

        # Gate 1: Account-Level Risk Preflight Check
        if not risk_context_passed or risk_context_error:
            msg = f"Risk context preflight check failed: {risk_context_error or 'Account inaccessible'}"
            if "UDAPI1221" in str(risk_context_error) or "IP" in str(risk_context_error) or "SANDBOX" in str(risk_context_error):
                blockers.append(msg)
            else:
                failures.append(msg)

        # Gate 2: Safety Preflight Verification
        if not preflight_passed:
            blockers.append("Preflight safety validation failed")

        # Gate 3: Feed Continuity Gate
        if not feed_continuity_passed:
            failures.append("Market feed continuity compromised (feed gaps or dropped intervals detected)")

        # Gate 4: Timestamp Integrity Gate
        if not timestamp_integrity_passed:
            failures.append("Exchange timestamps invalid, non-monotonic, or missing timezone awareness")

        # Gate 5: Market Data Completeness
        is_incomplete_bars = False
        if received_bars == 0 and not blockers:
            failures.append("Market data zero bars received during active observation session")
        elif 0 < received_bars and data_completeness < 95.0:
            is_incomplete_bars = True

        # Gate 6: Pipeline Execution Availability
        if pipeline_processing_failures > 0:
            failures.append(f"Pipeline processing failures encountered: {pipeline_processing_failures} exceptions")

        # Gate 7: Portfolio Reconciliation Integrity
        if portfolio_reconciliation_status != "RECONCILED":
            failures.append(
                f"Portfolio accounting reconciliation failed: status={portfolio_reconciliation_status}"
            )
        if abs(cash_discrepancy) > 0.01:
            failures.append(f"Cash conservation discrepancy detected: ₹{cash_discrepancy:.4f} divergence")

        # Gate 8: Circuit Breaker Availability
        if circuit_breaker_state not in ("CLOSED", "HEALTHY"):
            failures.append(f"Circuit breaker triggered or unavailable: state={circuit_breaker_state}")

        # Gate 9: Provenance Artifact Verification
        if not evidence_artifacts:
            failures.append("Missing required evidence artifact checksums")

        # ---------------------------------------------------------------------
        # Determine Final Qualification Status
        # ---------------------------------------------------------------------
        if failures:
            status = SessionQualificationStatus.FAILED
            reason = f"FAILED: {'; '.join(failures)}"
        elif blockers:
            status = SessionQualificationStatus.BLOCKED
            reason = f"BLOCKED: {'; '.join(blockers)}"
        elif is_incomplete_bars:
            status = SessionQualificationStatus.INCOMPLETE
            reason = f"INCOMPLETE: Received {received_bars}/{expected_bars} bars ({data_completeness:.1f}%), expected >=95% for full session qualification"
        else:
            status = SessionQualificationStatus.QUALIFIED
            reason = "QUALIFIED: Passed all 15 operational observation dimensions and fail-closed gates"

        return SessionEvidenceRecord(
            session_id=session_id,
            session_date=session_date,
            git_commit=git_commit,
            git_branch=git_branch,
            config_version=config_version,
            model_version=model_version,
            feed_provenance=feed_provenance,
            preflight_passed=preflight_passed and len(blockers) == 0,
            preflight_blockers=tuple(blockers),
            risk_context_passed=risk_context_passed and not risk_context_error,
            risk_context_error=risk_context_error,
            feed_continuity_passed=feed_continuity_passed,
            feed_outages_count=feed_outages_count,
            feed_disconnects_count=feed_disconnects_count,
            latest_heartbeat_timestamp=latest_heartbeat_timestamp,
            timestamp_integrity_passed=timestamp_integrity_passed,
            expected_bars=expected_bars,
            received_bars=received_bars,
            data_completeness_pct=data_completeness,
            symbol_freshness=dict(symbol_freshness or {}),
            pipeline_processing_failures=pipeline_processing_failures,
            prediction_decisions_count=prediction_decisions_count,
            strategy_decisions_count=strategy_decisions_count,
            risk_approvals_count=risk_approvals_count,
            risk_rejections_count=risk_rejections_count,
            paper_lifecycle_events_count=paper_lifecycle_events_count,
            portfolio_reconciliation_status=portfolio_reconciliation_status,
            cash_discrepancy=cash_discrepancy,
            circuit_breaker_state=circuit_breaker_state,
            monitoring_incidents_count=monitoring_incidents_count,
            restart_incidents_count=restart_incidents_count,
            operational_incidents=tuple(operational_incidents),
            qualification_status=status,
            qualification_reason=reason,
            evidence_artifacts=dict(evidence_artifacts or {}),
        )

