"""Historical Data Infrastructure & Readiness Audit modules for STOCK_BOT."""
from research.data.infrastructure_audit import (
    DataCapabilityStatus,
    DataQualityReport,
    DatasetInventoryRecord,
    HistoricalDataQualityValidator,
    PartitionGovernancePolicy,
    PointInTimeUniverseAssessment,
    RepositoryDataAuditor,
    ResearchCapabilityMatrix,
)
from research.data.ingestion import (
    BaseHistoricalSourceAdapter,
    DeterministicFixtureAdapter,
    HistoricalIngestionPipeline,
    IngestionConfig,
    IngestionManifest,
    NormalizedDailyBar,
    NSEBhavcopyIngestionAdapter,
    PilotIngestionResult,
    SourceProvider,
    SourceVerificationStatus,
    evaluate_candidate_historical_sources,
)

from research.data.coverage import (
    CorporateActionEvent,
    CorporateActionRegistry,
    CorporateActionType,
    HistoricalCoverageManager,
    MultiBatchIngestionResult,
    PointInTimeMembershipRecord,
    PointInTimeUniverseManager,
    SessionReconciliation,
    TargetCoverageAudit,
    UniverseActionType,
    audit_historical_coverage_readiness,
    reconcile_pilot_sessions,
)

from research.data.authoritative_acquisition import (
    AuthoritativeHistoricalSourceAdapter,
    AuthoritativeUniverseTimeline,
    CorporateActionAdjustmentEngine,
    HistoricalReconstitutionEvent,
    Phase19CoverageAuditResult,
    RawBatchProvenance,
    SourceAccessEvaluation,
    audit_candidate_sources_access,
    audit_phase19_historical_coverage,
    create_representative_historical_pilot,
)

from research.data.archive_recovery import (
    AuthoritativeReconstitutionTracker,
    BhavcopyFormat,
    HistoricalArchiveLedger,
    IndexReconstitutionRecord,
    NSELegacyBhavcopyAdapter,
    SessionLedgerEntry,
    UnifiedNSEBhavcopyAdapter,
    create_and_verify_legacy_sample_archive,
)

from research.data.archive_execution import (
    AcquisitionState,
    ArchiveProvenanceRecord,
    Phase21ArchiveExecutionEngine,
)
from research.data.bulk_recovery import (
    DateLevelLedgerEntry,
    Phase22BulkRecoveryEngine,
)
from research.data.calendar_audit import (
    CalendarAuditEngine,
    CalendarSessionType,
    HistoricalHolidayRecord,
    SpecialSessionRecord,
)
from research.data.resumable_bulk import (
    Phase23ResumableIngestionEngine,
    SessionAcquisitionState,
    WorklistSessionEntry,
)
from research.data.calendar_reconciliation import (
    CalendarSessionClassification,
    CalendarUniversePartition,
    Phase25DenominatorReconciliationEngine,
)
from research.data.historical_bulk_acquisition import (
    Phase26HistoricalBulkAcquisitionEngine,
)
from research.data.historical_bulk_acquisition_q2_q4 import (
    Phase27Q2Q4AcquisitionEngine,
)
from research.data.historical_bulk_acquisition_2017 import (
    Phase28FullYear2017AcquisitionEngine,
)
from research.data.historical_bulk_acquisition_2018 import (
    Phase29FullYear2018AcquisitionEngine,
)
from research.data.historical_bulk_acquisition_2019 import (
    Phase30FullYear2019AcquisitionEngine,
)
from research.data.historical_bulk_acquisition_2020 import (
    CORRECTED_VERIFIED_HOLIDAYS,
    Phase31FullYear2020AcquisitionEngine,
)
from research.data.historical_bulk_acquisition_2021 import (
    Phase32FullYear2021AcquisitionEngine,
)
from research.data.historical_bulk_acquisition_2022 import (
    Phase33FullYear2022AcquisitionEngine,
)
from research.data.historical_bulk_acquisition_2023 import (
    Phase34FullYear2023AcquisitionEngine,
)
from research.data.historical_bulk_acquisition_2024 import (
    Phase35FullYear2024AcquisitionEngine,
)
from research.data.historical_bulk_acquisition_2025 import (
    Phase36FullYear2025AcquisitionEngine,
)
from research.data.historical_bulk_acquisition_2026 import (
    Phase37FullYear2026AcquisitionEngine,
)
from research.data.phase38_reconciliation_audit import (
    Phase38ReconciliationAuditEngine,
)
from research.data.corporate_actions_model import (
    AdjustmentMethod,
    CorporateActionEventType,
    CorporateActionRecord,
    EventVerificationStatus,
    Phase39CorporateActionAuditEngine,
    VersionedCorporateActionRegistry,
    CorporateActionAdjustmentService,
)
from research.data.corporate_actions_reconciliation import (
    CorporateActionAdjustmentServiceV2,
    CorporateActionSyntheticFixtureHarness,
    OfficialCorporateActionRegistry,
    Phase40CorporateActionReconciliationEngine,
    RatioConventionSpec,
    ReturnSeriesType,
)
from research.data.corporate_actions_coverage import (
    AdjustmentSemanticsUnresolvedError,
    CoverageCategory,
    CorporateActionAdjustmentServiceV3,
    DerivedAdjustedDatasetGeneratorV2,
    OfficialSourceProvenanceTracker,
    Phase41CorporateActionAuditEngine,
    Phase41CorporateActionRegistry,
    Phase41CoverageMatrixBuilder,
    PrimarySourceVerificationError,
    SymbolCategoryCoverage,
)
from research.data.universe_reconstruction import (
    IndexReconstitutionEvent,
    Nifty50CoverageAndIntegrityAuditor,
    PointInTimeMembershipInterval,
    PointInTimeMembershipLookupAPI,
    PointInTimeUniverseLedger,
    ReconstitutionActionType,
    UniverseEvidenceStatus,
)
from research.data.nifty50_constituency_reconstruction import (
    ConstituencyCoverageMetric,
    EvidenceConflictResolution,
    EvidenceGapRecord,
    Nifty50FullConstituencyReconstructor,
    PointInTimeFullMembershipAPI,
)
from research.data.constituency_gap_resolution import (
    DailyRosterAssessment,
    DailyRosterCertificationStatus,
    Nifty50GapResolutionAndCertificationEngine,
    ResolvedEvidenceGap,
)
from research.data.final_roster_audit import (
    Nifty50FinalRosterAuditEngine,
    PointInTimeMembershipAPIV4,
    SessionDiscrepancyReconciliation,
)
from research.data.corporate_actions_inventory import (
    CorporateActionInventoryItem,
    HighPriorityCaseAudit,
    Nifty50CorporateActionsInventoryEngine,
)
from research.data.dividend_audit import (
    DividendAdjustmentStatus,
    DividendCoverageSummary,
    DividendLedgerRecord,
    DividendTermsStatus,
    DividendType,
    DividendVerificationStatus,
    InvalidDividendAmountError,
    InvalidReferencePriceError,
    Nifty50DividendAuditEngine,
    ReturnSeriesSpecification,
)
from research.data.dividend_acquisition import (
    AcquisitionBatchResult,
    DiscrepancyType,
    DividendAcquisitionWorklistManager,
    EventDiscrepancyRecord,
    Nifty50DividendAcquisitionEngine,
    SourceToEventMapping,
)
from research.data.dividend_recovery import (
    DiscrepancyResolutionStatus,
    HistoricalArchiveLimitation,
    HistoricalLimitationCategory,
    Nifty50DividendRecoveryEngine,
    Phase49DiscrepancyRecord,
)
from research.data.dividend_evidence_integrity import (
    AuditedEventRecord,
    DiscrepancyCrosswalkItem,
    EvidenceVerificationStatus,
    Nifty50DividendEvidenceIntegrityEngine,
)
from research.data.dividend_gap_recovery import (
    CandidateEvidenceClassification,
    HardenedTemporalValidator,
    Nifty50DividendGapRecoveryEngine,
    Phase51AuditedEventRecord,
    TemporalValidationFinding,
    TemporalValidationType,
)
from research.data.ledger_transition_audit import (
    EventTransitionRecord,
    Nifty50LedgerTransitionAuditor,
    RelianceAdjudicationRecord,
)
from research.data.prioritized_dividend_recovery import (
    GapPriorityTier,
    Nifty50PrioritizedDividendRecoveryEngine,
    RankedHistoricalGapRecord,
)
from research.data.candidate_adjudication import (
    CandidateAdjudicationRecord,
    CandidateEconomicEventMapping,
    Nifty50CandidateAdjudicationEngine,
)
from research.data.tier1_candidate_validation import (
    CandidateTransitionRecord,
    Nifty50Tier1ValidationEngine,
    Tier1AdjudicationCategory,
    Tier1CandidateAuditRecord,
)



__all__ = [
    "AcquisitionState",
    "ArchiveProvenanceRecord",
    "AuthoritativeHistoricalSourceAdapter",
    "AuthoritativeReconstitutionTracker",
    "AuthoritativeUniverseTimeline",
    "BaseHistoricalSourceAdapter",
    "BhavcopyFormat",
    "CalendarAuditEngine",
    "CalendarSessionClassification",
    "CalendarSessionType",
    "CalendarUniversePartition",
    "CorporateActionAdjustmentEngine",
    "CorporateActionEvent",
    "CorporateActionRegistry",
    "CorporateActionType",
    "AcquisitionBatchResult",
    "DiscrepancyType",
    "DividendAcquisitionWorklistManager",
    "DividendAdjustmentStatus",
    "DividendCoverageSummary",
    "DividendLedgerRecord",
    "DividendTermsStatus",
    "DividendType",
    "DividendVerificationStatus",
    "EventDiscrepancyRecord",
    "InvalidDividendAmountError",
    "InvalidReferencePriceError",
    "Nifty50DividendAcquisitionEngine",
    "Nifty50DividendAuditEngine",
    "ReturnSeriesSpecification",
    "SourceToEventMapping",
    "CORRECTED_VERIFIED_HOLIDAYS",
    "DataCapabilityStatus",
    "DataQualityReport",
    "DatasetInventoryRecord",
    "DateLevelLedgerEntry",
    "DeterministicFixtureAdapter",
    "HistoricalArchiveLedger",
    "HistoricalCoverageManager",
    "HistoricalDataQualityValidator",
    "HistoricalHolidayRecord",
    "HistoricalIngestionPipeline",
    "HistoricalReconstitutionEvent",
    "IndexReconstitutionRecord",
    "IngestionConfig",
    "IngestionManifest",
    "MultiBatchIngestionResult",
    "NSEBhavcopyIngestionAdapter",
    "NSELegacyBhavcopyAdapter",
    "NormalizedDailyBar",
    "PartitionGovernancePolicy",
    "Phase19CoverageAuditResult",
    "Phase21ArchiveExecutionEngine",
    "Phase22BulkRecoveryEngine",
    "Phase23ResumableIngestionEngine",
    "Phase25DenominatorReconciliationEngine",
    "Phase26HistoricalBulkAcquisitionEngine",
    "Phase27Q2Q4AcquisitionEngine",
    "Phase28FullYear2017AcquisitionEngine",
    "Phase29FullYear2018AcquisitionEngine",
    "Phase30FullYear2019AcquisitionEngine",
    "Phase31FullYear2020AcquisitionEngine",
    "Phase32FullYear2021AcquisitionEngine",
    "Phase33FullYear2022AcquisitionEngine",
    "Phase34FullYear2023AcquisitionEngine",
    "Phase35FullYear2024AcquisitionEngine",
    "Phase36FullYear2025AcquisitionEngine",
    "Phase37FullYear2026AcquisitionEngine",
    "Phase38ReconciliationAuditEngine",
    "Phase39CorporateActionAuditEngine",
    "Phase40CorporateActionReconciliationEngine",
    "Phase41CorporateActionAuditEngine",
    "Phase41CorporateActionRegistry",
    "CorporateActionAdjustmentServiceV3",
    "OfficialSourceProvenanceTracker",
    "Phase41CoverageMatrixBuilder",
    "DerivedAdjustedDatasetGeneratorV2",
    "CoverageCategory",
    "SymbolCategoryCoverage",
    "AdjustmentSemanticsUnresolvedError",
    "PrimarySourceVerificationError",
    "PointInTimeMembershipInterval",
    "IndexReconstitutionEvent",
    "PointInTimeUniverseLedger",
    "PointInTimeMembershipLookupAPI",
    "Nifty50CoverageAndIntegrityAuditor",
    "Nifty50FullConstituencyReconstructor",
    "PointInTimeFullMembershipAPI",
    "EvidenceConflictResolution",
    "EvidenceGapRecord",
    "ConstituencyCoverageMetric",
    "Nifty50GapResolutionAndCertificationEngine",
    "ResolvedEvidenceGap",
    "DailyRosterAssessment",
    "DailyRosterCertificationStatus",
    "CorporateActionInventoryItem",
    "HighPriorityCaseAudit",
    "Nifty50CorporateActionsInventoryEngine",
    "Nifty50FinalRosterAuditEngine",
    "PointInTimeMembershipAPIV4",
    "SessionDiscrepancyReconciliation",
    "UniverseEvidenceStatus",
    "ReconstitutionActionType",
    "OfficialCorporateActionRegistry",
    "CorporateActionAdjustmentServiceV2",
    "CorporateActionSyntheticFixtureHarness",
    "RatioConventionSpec",
    "ReturnSeriesType",
    "CorporateActionRecord",
    "CorporateActionEventType",
    "EventVerificationStatus",
    "AdjustmentMethod",
    "VersionedCorporateActionRegistry",
    "CorporateActionAdjustmentService",
    "PilotIngestionResult",
    "PointInTimeMembershipRecord",
    "PointInTimeUniverseAssessment",
    "PointInTimeUniverseManager",
    "RawBatchProvenance",
    "RepositoryDataAuditor",
    "ResearchCapabilityMatrix",
    "SessionAcquisitionState",
    "SessionLedgerEntry",
    "SessionReconciliation",
    "SourceAccessEvaluation",
    "SourceProvider",
    "SourceVerificationStatus",
    "SpecialSessionRecord",
    "TargetCoverageAudit",
    "UnifiedNSEBhavcopyAdapter",
    "UniverseActionType",
    "WorklistSessionEntry",
    "audit_candidate_sources_access",
    "audit_historical_coverage_readiness",
    "audit_phase19_historical_coverage",
    "create_and_verify_legacy_sample_archive",
    "create_representative_historical_pilot",
    "evaluate_candidate_historical_sources",
    "reconcile_pilot_sessions",
    "CandidateEvidenceClassification",
    "TemporalValidationType",
    "TemporalValidationFinding",
    "HardenedTemporalValidator",
    "Phase51AuditedEventRecord",
    "Nifty50DividendGapRecoveryEngine",
    "EventTransitionRecord",
    "RelianceAdjudicationRecord",
    "Nifty50LedgerTransitionAuditor",
    "GapPriorityTier",
    "RankedHistoricalGapRecord",
    "Nifty50PrioritizedDividendRecoveryEngine",
    "CandidateAdjudicationRecord",
    "CandidateEconomicEventMapping",
    "Nifty50CandidateAdjudicationEngine",
    "CandidateTransitionRecord",
    "Nifty50Tier1ValidationEngine",
    "Tier1AdjudicationCategory",
    "Tier1CandidateAuditRecord",
]



