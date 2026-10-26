"""Authoritative Causal Lineage Enforcer for STOCK_BOT Phase 08.3.

Enforces point-in-time availability boundaries, symbol/timeframe consistency,
cryptographic digest verification, and reproducible linkage from research evidence
to paper decision records.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Mapping, Sequence
import pandas as pd

from research.contracts.models import ResearchContext, ResearchDocument
from research.lineage.contracts import (
    CausalAvailabilityError,
    DecisionEvidenceLineage,
    EvidenceStatus,
    LineageError,
    LineageFingerprintMismatchError,
    LineageIdentityMismatchError,
    LineageValidationResult,
    ResearchEvidenceRecord,
    _require_aware,
)


class CausalLineageEnforcer:
    """Strict point-in-time causal verification and evidence lineage authority."""

    def __init__(
        self,
        *,
        default_max_age_seconds: float | None = 86400.0 * 7,  # 7 days max evidence age by default
        fail_closed: bool = True,
    ) -> None:
        self.default_max_age_seconds = default_max_age_seconds
        self.fail_closed = fail_closed

    def enforce_causal_availability(
        self,
        evidence: ResearchEvidenceRecord,
        decision_time: datetime | pd.Timestamp,
    ) -> None:
        """Enforce strict point-in-time causality on a single evidence record.

        Raises CausalAvailabilityError immediately if available_at > decision_time.
        """
        dec_utc = _require_aware(decision_time, "decision_time")
        if evidence.available_at > dec_utc:
            raise CausalAvailabilityError(
                f"Lookahead causality violation: evidence '{evidence.evidence_id}' "
                f"available_at ({evidence.available_at.isoformat()}) > "
                f"decision_time ({dec_utc.isoformat()})"
            )

    def verify_single_evidence(
        self,
        evidence: ResearchEvidenceRecord,
        *,
        decision_time: datetime | pd.Timestamp,
        expected_symbol: str | None = None,
        expected_timeframe: str | None = None,
        max_age_seconds: float | None = None,
    ) -> LineageValidationResult:
        """Validate one research evidence record against a decision context."""
        if not isinstance(evidence, ResearchEvidenceRecord):
            raise TypeError("evidence must be a ResearchEvidenceRecord")

        dec_utc = _require_aware(decision_time, "decision_time")
        reasons: list[str] = []
        status = EvidenceStatus.VALID

        # 1. Structural Fingerprint Verification
        expected_fp = evidence.computed_fingerprint()
        if evidence.fingerprint != expected_fp:
            reasons.append(
                f"Fingerprint mismatch on evidence '{evidence.evidence_id}': "
                f"declared '{evidence.fingerprint[:16]}...' != computed '{expected_fp[:16]}...'"
            )
            status = EvidenceStatus.INVALID

        # 2. Point-in-time Causality Verification
        if evidence.available_at > dec_utc:
            reasons.append(
                f"Lookahead causality violation: evidence '{evidence.evidence_id}' "
                f"available_at ({evidence.available_at.isoformat()}) > "
                f"decision_time ({dec_utc.isoformat()})"
            )
            status = EvidenceStatus.INVALID

        # 3. Symbol Integrity
        if expected_symbol is not None and evidence.symbol:
            norm_expected = expected_symbol.strip().upper()
            if evidence.symbol != norm_expected:
                reasons.append(
                    f"Symbol mismatch on evidence '{evidence.evidence_id}': "
                    f"expected '{norm_expected}', got '{evidence.symbol}'"
                )
                status = EvidenceStatus.INVALID

        # 4. Timeframe Integrity
        if expected_timeframe is not None and evidence.timeframe:
            if evidence.timeframe != expected_timeframe:
                reasons.append(
                    f"Timeframe mismatch on evidence '{evidence.evidence_id}': "
                    f"expected '{expected_timeframe}', got '{evidence.timeframe}'"
                )
                status = EvidenceStatus.INVALID

        # 5. Staleness Verification (only if structurally valid and causal)
        effective_max_age = max_age_seconds if max_age_seconds is not None else self.default_max_age_seconds
        if status is EvidenceStatus.VALID and effective_max_age is not None:
            age_sec = (dec_utc - evidence.available_at).total_seconds()
            if age_sec > effective_max_age:
                reasons.append(
                    f"Evidence '{evidence.evidence_id}' is stale: age {age_sec:.1f}s "
                    f"exceeds max_age {effective_max_age:.1f}s"
                )
                status = EvidenceStatus.STALE

        is_valid = status in {EvidenceStatus.VALID, EvidenceStatus.STALE} and not any(
            "mismatch" in r.lower() or "violation" in r.lower() for r in reasons
        )

        return LineageValidationResult(
            is_valid=is_valid,
            status=status,
            reasons=tuple(reasons),
            composite_lineage_hash=expected_fp,
            evidence_records=(evidence,),
        )

    def verify_lineage(
        self,
        evidence_records: Sequence[ResearchEvidenceRecord],
        *,
        decision_time: datetime | pd.Timestamp,
        expected_symbol: str,
        expected_timeframe: str | None = None,
        max_age_seconds: float | None = None,
    ) -> LineageValidationResult:
        """Verify a collection of evidence records against decision context."""
        dec_utc = _require_aware(decision_time, "decision_time")
        all_reasons: list[str] = []
        overall_status = EvidenceStatus.VALID
        has_invalid = False
        has_stale = False
        has_incomplete = False

        verified_records: list[ResearchEvidenceRecord] = []
        for ev in evidence_records:
            res = self.verify_single_evidence(
                ev,
                decision_time=dec_utc,
                expected_symbol=expected_symbol,
                expected_timeframe=expected_timeframe,
                max_age_seconds=max_age_seconds,
            )
            if not res.is_valid or res.status is EvidenceStatus.INVALID:
                has_invalid = True
                all_reasons.extend(res.reasons)
            elif res.status is EvidenceStatus.STALE:
                has_stale = True
                all_reasons.extend(res.reasons)
            elif res.status is EvidenceStatus.INCOMPLETE:
                has_incomplete = True
                all_reasons.extend(res.reasons)

            verified_records.append(ev)

        if has_invalid:
            overall_status = EvidenceStatus.INVALID
        elif has_incomplete:
            overall_status = EvidenceStatus.INCOMPLETE
        elif has_stale:
            overall_status = EvidenceStatus.STALE

        is_valid = overall_status in {EvidenceStatus.VALID, EvidenceStatus.STALE}

        return LineageValidationResult(
            is_valid=is_valid,
            status=overall_status,
            reasons=tuple(all_reasons),
            composite_lineage_hash="",
            evidence_records=tuple(verified_records),
        )

    def build_decision_lineage(
        self,
        *,
        decision_id: str,
        candidate_id: str,
        symbol: str,
        decision_timestamp: datetime | pd.Timestamp,
        evidence_records: Sequence[ResearchEvidenceRecord] = (),
        feature_version: str = "v1.0",
        model_version: str = "phase9-logistic-v1",
        policy_version: str = "M4-DECISION-v1.0",
        paper_run_id: str | None = None,
        provenance: Mapping[str, str] | None = None,
    ) -> DecisionEvidenceLineage:
        """Construct, validate, and bind immutable DecisionEvidenceLineage."""
        dec_utc = _require_aware(decision_timestamp, "decision_timestamp")
        norm_sym = symbol.strip().upper()

        val_result = self.verify_lineage(
            evidence_records,
            decision_time=dec_utc,
            expected_symbol=norm_sym,
        )

        if not val_result.is_valid and self.fail_closed:
            raise LineageError(
                f"Lineage verification failed for decision '{decision_id}': "
                f"{'; '.join(val_result.reasons)}"
            )

        val_status = "VALID" if val_result.is_valid else "REJECTED"

        lineage = DecisionEvidenceLineage(
            decision_id=decision_id,
            candidate_id=candidate_id,
            symbol=norm_sym,
            decision_timestamp=dec_utc,
            evidence_records=tuple(evidence_records),
            feature_version=feature_version,
            model_version=model_version,
            policy_version=policy_version,
            paper_run_id=paper_run_id,
            validation_status=val_status,
            rejection_reasons=val_result.reasons,
            provenance=dict(provenance or {}),
        )
        return lineage

    @staticmethod
    def create_evidence_from_document(
        doc: ResearchDocument,
        *,
        dataset_id: str = "RESEARCH_CORPUS",
        dataset_version: str = "v1.0",
        target_symbol: str = "",
        timeframe: str = "5m",
        experiment_id: str | None = None,
        experiment_fingerprint: str | None = None,
    ) -> ResearchEvidenceRecord:
        """Convert an existing ResearchDocument into a typed ResearchEvidenceRecord."""
        if not isinstance(doc, ResearchDocument):
            raise TypeError("doc must be a ResearchDocument")

        sym = target_symbol.strip().upper()
        if not sym and doc.symbols:
            sym = doc.symbols[0].strip().upper()

        raw_payload = {
            "evidence_id": f"ev-{doc.document_id}",
            "source_artifact": "ResearchDocument",
            "dataset_id": dataset_id,
            "dataset_version": dataset_version,
            "experiment_id": experiment_id,
            "experiment_fingerprint": experiment_fingerprint,
            "source_timestamp": _require_aware(doc.published_at, "published_at").isoformat(),
            "observation_timestamp": _require_aware(doc.observed_at, "observed_at").isoformat(),
            "available_at": _require_aware(doc.available_at, "available_at").isoformat(),
            "symbol": sym,
            "timeframe": timeframe,
            "provenance": {"source_id": doc.source_id, "external_id": doc.external_id},
            "metadata": {
                "title": doc.title,
                "content_hash": doc.content_hash,
                "language": doc.language,
                "entities": list(doc.entities),
            },
        }

        import json
        import hashlib
        canonical_json = json.dumps(raw_payload, sort_keys=True, separators=(",", ":"))
        fp = hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()

        return ResearchEvidenceRecord(
            evidence_id=f"ev-{doc.document_id}",
            source_artifact="ResearchDocument",
            fingerprint=fp,
            dataset_id=dataset_id,
            dataset_version=dataset_version,
            experiment_id=experiment_id,
            experiment_fingerprint=experiment_fingerprint,
            source_timestamp=doc.published_at,
            observation_timestamp=doc.observed_at,
            available_at=doc.available_at,
            status=EvidenceStatus.VALID,
            symbol=sym,
            timeframe=timeframe,
            provenance={"source_id": doc.source_id, "external_id": doc.external_id},
            metadata={
                "title": doc.title,
                "content_hash": doc.content_hash,
                "language": doc.language,
                "entities": list(doc.entities),
            },
        )

    @staticmethod
    def create_evidence_from_context(
        ctx: ResearchContext,
        *,
        dataset_id: str = "RESEARCH_CORPUS",
        dataset_version: str = "v1.0",
        timeframe: str = "5m",
    ) -> tuple[ResearchEvidenceRecord, ...]:
        """Convert an existing ResearchContext into a tuple of ResearchEvidenceRecords."""
        if not isinstance(ctx, ResearchContext):
            raise TypeError("ctx must be a ResearchContext")

        records: list[ResearchEvidenceRecord] = []
        for doc in ctx.documents:
            rec = CausalLineageEnforcer.create_evidence_from_document(
                doc,
                dataset_id=dataset_id,
                dataset_version=dataset_version,
                target_symbol=ctx.symbol,
                timeframe=timeframe,
            )
            records.append(rec)
        return tuple(records)
