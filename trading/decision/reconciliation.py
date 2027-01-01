"""Deterministic gate reconciliation engine for Module M4.

Reconciles market data, research context, M3 news risk, prediction, strategy,
portfolio constraints, and pre-trade risk limits into an authoritative final
DecisionStatus and EligibilityStatus.
"""
from __future__ import annotations

from typing import Sequence
from trading.decision.contracts import (
    DecisionGateName,
    DecisionStatus,
    EligibilityStatus,
    GateResult,
)
from trading.risk.news_risk_contracts import NewsRiskGateStatus


class DecisionReconciler:
    """Authoritative gate reconciliation authority."""

    def reconcile(
        self,
        gate_results: Sequence[GateResult],
        *,
        news_risk_gate_status: NewsRiskGateStatus | None = None,
        fail_safe_on_unknown: bool = True,
    ) -> tuple[DecisionStatus, EligibilityStatus, tuple[str, ...], tuple[str, ...], str]:
        """Reconcile gate results into (decision_status, eligibility_status, reasons, warnings, explanation)."""
        reasons: list[str] = []
        warnings: list[str] = []
        has_hard_block = False
        has_review_condition = False
        has_data_unavailable = False
        has_invalid_input = False
        has_expired = False
        has_error = False

        # 1. Process individual gate results
        for g in gate_results:
            if g.status in {"ERROR"}:
                has_error = True
                if g.reason and g.reason not in reasons:
                    reasons.append(g.reason)
            elif g.status in {"INVALID_INPUT", "MALFORMED"}:
                has_invalid_input = True
                if g.reason and g.reason not in reasons:
                    reasons.append(g.reason)
            elif g.status in {"DATA_UNAVAILABLE", "MISSING", "STALE"}:
                has_data_unavailable = True
                if g.reason and g.reason not in reasons:
                    reasons.append(g.reason)
            elif g.status in {"EXPIRED"}:
                has_expired = True
                if g.reason and g.reason not in reasons:
                    reasons.append(g.reason)
            elif g.blocked or not g.passed:
                if g.status in {"WARN", "REVIEW_REQUIRED", "UNCERTAIN"}:
                    has_review_condition = True
                    if g.reason and g.reason not in warnings:
                        warnings.append(g.reason)
                else:
                    has_hard_block = True
                    if g.reason and g.reason not in reasons:
                        reasons.append(g.reason)
            else:
                # Gate passed, but may have warnings
                if g.status in {"WARN", "REVIEW_REQUIRED"}:
                    has_review_condition = True
                    if g.reason and g.reason not in warnings:
                        warnings.append(g.reason)

        # 2. Strict M3 NewsRiskGate invariant check
        if news_risk_gate_status is NewsRiskGateStatus.BLOCK:
            has_hard_block = True
            msg = "M3 News Risk Gate BLOCKED; positive prediction/strategy cannot override."
            if msg not in reasons:
                reasons.append(msg)
        elif news_risk_gate_status in {NewsRiskGateStatus.UNKNOWN, NewsRiskGateStatus.ERROR}:
            if fail_safe_on_unknown:
                has_hard_block = True
                msg = f"M3 News Risk Gate {news_risk_gate_status.value}; failing closed under fail-safe policy."
                if msg not in reasons:
                    reasons.append(msg)
            else:
                has_review_condition = True
                warnings.append(f"M3 News Risk Gate {news_risk_gate_status.value}; requires manual verification.")
        elif news_risk_gate_status is NewsRiskGateStatus.WARN:
            has_review_condition = True
            warnings.append("M3 News Risk Gate WARN; non-critical adverse news detected.")

        # 3. Deterministic Precedence Hierarchy
        if has_error:
            status = DecisionStatus.ERROR
            eligibility = EligibilityStatus.NOT_ELIGIBLE
            expl = f"Evaluation failed due to runtime error: {'; '.join(reasons)}"
        elif has_invalid_input:
            status = DecisionStatus.INVALID_INPUT
            eligibility = EligibilityStatus.NOT_ELIGIBLE
            expl = f"Candidate rejected due to invalid input contracts: {'; '.join(reasons)}"
        elif has_data_unavailable:
            status = DecisionStatus.DATA_UNAVAILABLE
            eligibility = EligibilityStatus.NOT_ELIGIBLE
            expl = f"Candidate rejected due to missing or stale upstream data: {'; '.join(reasons)}"
        elif has_expired:
            status = DecisionStatus.EXPIRED
            eligibility = EligibilityStatus.NOT_ELIGIBLE
            expl = f"Candidate expired beyond maximum validity window: {'; '.join(reasons)}"
        elif has_hard_block:
            status = DecisionStatus.BLOCKED
            eligibility = EligibilityStatus.NOT_ELIGIBLE
            expl = f"Candidate blocked by mandatory pre-trade risk controls: {'; '.join(reasons)}"
        elif has_review_condition:
            status = DecisionStatus.REVIEW_REQUIRED
            eligibility = EligibilityStatus.REVIEW_REQUIRED
            expl = f"Candidate passed mandatory gates but has conditions requiring review: {'; '.join(warnings)}"
        else:
            status = DecisionStatus.ELIGIBLE_FOR_REVIEW
            eligibility = EligibilityStatus.ELIGIBLE_FOR_REVIEW
            expl = "Candidate satisfied all pre-trade risk and strategy gates; eligible for operator authorization."

        return (
            status,
            eligibility,
            tuple(reasons),
            tuple(warnings),
            expl,
        )
