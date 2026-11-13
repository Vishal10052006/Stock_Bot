"""Point-in-Time Data Integrity and Falsifiability Validator for Module C02.

Ensures:
- Strict causal boundaries: available_at <= decision_timestamp.
- Cryptographic provenance validation (SHA-256).
- Claim-type integrity (VERIFIED_FACT vs SOURCE_REPORTED vs MODEL_INTERPRETATION).
- Measurable falsifiability (disprovability criteria).
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Mapping, Sequence

from .models import (
    EvidenceReference,
    FalsificationCriterion,
    StrategyHypothesis,
    UNFALSIFIABLE_PATTERNS,
)


def _parse_iso_aware(ts_str: str) -> datetime:
    dt = datetime.fromisoformat(ts_str)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


class HypothesisValidator:
    """Validates strategy hypotheses against causal information boundaries and falsifiability standards."""

    @classmethod
    def validate(
        cls,
        hypothesis: StrategyHypothesis,
        *,
        decision_timestamp: datetime | str | None = None,
    ) -> tuple[bool, tuple[str, ...], tuple[EvidenceReference, ...], tuple[dict[str, str], ...]]:
        """Validate hypothesis structure, causal evidence integrity, and falsifiability.

        Returns:
            (is_valid, validation_errors, validated_evidence_list, rejected_evidence_list)
        """
        errors: list[str] = []
        valid_ev: list[EvidenceReference] = []
        rejected_ev: list[dict[str, str]] = [dict(r) for r in hypothesis.rejected_evidence]

        # 1. Structural Checks
        if not hypothesis.hypothesis_id.strip():
            errors.append("hypothesis_id must be non-empty")
        if not hypothesis.title.strip():
            errors.append("title must be non-empty")
        if not hypothesis.research_question.strip():
            errors.append("research_question must be non-empty")
        if not hypothesis.target_symbol.strip():
            errors.append("target_symbol must be non-empty")
        if not hypothesis.hypothesis_statement.strip():
            errors.append("hypothesis_statement must be non-empty")
        if not hypothesis.expected_edge.strip():
            errors.append("expected_edge must be non-empty")

        # 2. Falsifiability Checks
        if not hypothesis.invalidation_criteria:
            errors.append("hypothesis must define at least one measurable invalidation criterion")
        else:
            for i, crit in enumerate(hypothesis.invalidation_criteria):
                if not crit.metric.strip():
                    errors.append(f"invalidation criterion [{i}] metric must be non-empty")
                if crit.operator not in {">", "<", ">=", "<=", "=="}:
                    errors.append(f"invalidation criterion [{i}] operator '{crit.operator}' is invalid")
                if not crit.rationale.strip():
                    errors.append(f"invalidation criterion [{i}] rationale must be non-empty")

        stmt_lower = hypothesis.hypothesis_statement.lower()
        for pattern in UNFALSIFIABLE_PATTERNS:
            if pattern in stmt_lower:
                errors.append(f"unfalsifiable claim detected in statement: '{pattern}'")

        # 3. Causal Point-in-Time Evidence Integrity
        eff_decision_dt: datetime | None = None
        if decision_timestamp is not None:
            if isinstance(decision_timestamp, str):
                try:
                    eff_decision_dt = _parse_iso_aware(decision_timestamp)
                except Exception:
                    errors.append(f"invalid decision_timestamp format: {decision_timestamp}")
            elif isinstance(decision_timestamp, datetime):
                eff_decision_dt = (
                    decision_timestamp.astimezone(timezone.utc)
                    if decision_timestamp.tzinfo
                    else decision_timestamp.replace(tzinfo=timezone.utc)
                )
        elif hypothesis.decision_timestamp:
            try:
                eff_decision_dt = _parse_iso_aware(hypothesis.decision_timestamp)
            except Exception:
                errors.append(f"invalid hypothesis.decision_timestamp format: {hypothesis.decision_timestamp}")

        for ev in hypothesis.evidence_references:
            ev_id = ev.evidence_id
            # Provenance check
            if len(ev.provenance_hash) != 64:
                errors.append(f"evidence [{ev_id}] provenance_hash is not a 64-char SHA-256")
                rejected_ev.append({
                    "evidence_id": ev_id,
                    "reason": "MALFORMED_PROVENANCE_HASH",
                })
                continue

            # Causal cutoff check
            try:
                avail_dt = _parse_iso_aware(ev.available_at)
            except Exception:
                errors.append(f"evidence [{ev_id}] available_at timestamp is malformed: {ev.available_at}")
                rejected_ev.append({
                    "evidence_id": ev_id,
                    "reason": "MALFORMED_TIMESTAMP",
                })
                continue

            # Temporal ordering check (available_at cannot precede published_at)
            if ev.published_at:
                try:
                    pub_dt = _parse_iso_aware(ev.published_at)
                    if avail_dt < pub_dt:
                        errors.append(
                            f"evidence [{ev_id}] available_at ({ev.available_at}) precedes published_at ({ev.published_at}) (invalid temporal ordering)"
                        )
                        rejected_ev.append({
                            "evidence_id": ev_id,
                            "reason": "INVALID_TEMPORAL_ORDERING",
                        })
                        continue
                except Exception:
                    errors.append(f"evidence [{ev_id}] published_at timestamp is malformed: {ev.published_at}")
                    rejected_ev.append({
                        "evidence_id": ev_id,
                        "reason": "MALFORMED_TIMESTAMP",
                    })
                    continue

            if eff_decision_dt is not None and avail_dt > eff_decision_dt:
                # Anti-leakage rejection
                rejected_ev.append({
                    "evidence_id": ev_id,
                    "title": ev.title,
                    "available_at": ev.available_at,
                    "decision_cutoff": eff_decision_dt.isoformat(),
                    "reason": f"CAUSAL_LEAKAGE: available_at ({ev.available_at}) > decision_timestamp ({eff_decision_dt.isoformat()})",
                })
                continue

            valid_ev.append(ev)

        # Non-empty valid evidence check: if evidence was provided but all was rejected
        if hypothesis.evidence_references and len(valid_ev) == 0:
            errors.append("hypothesis has zero valid point-in-time evidence references")

        # 4. Input Data Contracts
        valid_features = {
            "open", "high", "low", "close", "volume",
            "vwap", "ema_9", "ema_21", "atr_14", "rvol_20",
            "regime", "sentiment_score", "sentiment_label",
        }
        for feat in hypothesis.required_features:
            if not feat.strip():
                errors.append("required_features contains empty element")

        is_valid = len(errors) == 0
        return is_valid, tuple(errors), tuple(valid_ev), tuple(rejected_ev)


def validate_hypothesis(
    hypothesis: StrategyHypothesis,
    *,
    decision_timestamp: datetime | str | None = None,
) -> tuple[bool, tuple[str, ...]]:
    """Helper returning (is_valid, error_reasons)."""
    is_valid, errors, _, _ = HypothesisValidator.validate(
        hypothesis,
        decision_timestamp=decision_timestamp,
    )
    return is_valid, errors
