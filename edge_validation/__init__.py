"""Edge Gate continuous validation package."""

from .calendar_check import CalendarIntegrityReport, check_market_data_integrity
from .fingerprint import compute_validation_fingerprint, dataset_content_hash
from .gate import EdgeGate
from .models import (
    DEFAULT_EDGE_GATE_RULES_PATH,
    DEFAULT_EDGE_GATE_V2_RULES_PATH,
    EdgeState,
    EdgeStatus,
    GateRules,
    ValidationRun,
)
from .runner import (
    append_trial_ledger_record,
    build_coin_toss_benchmark_dataset,
    build_shifted_signal_placebo_dataset,
    run_phase2_validation,
    run_validation,
)
from .startup import StartupHookResult, is_market_hours_ist, startup_edge_validation
from .store import CorruptedStoreError, EdgeValidationStore

__all__ = [
    "CalendarIntegrityReport",
    "CorruptedStoreError",
    "DEFAULT_EDGE_GATE_RULES_PATH",
    "DEFAULT_EDGE_GATE_V2_RULES_PATH",
    "EdgeGate",
    "EdgeState",
    "EdgeStatus",
    "EdgeValidationStore",
    "GateRules",
    "StartupHookResult",
    "ValidationRun",
    "append_trial_ledger_record",
    "build_coin_toss_benchmark_dataset",
    "build_shifted_signal_placebo_dataset",
    "check_market_data_integrity",
    "compute_validation_fingerprint",
    "dataset_content_hash",
    "is_market_hours_ist",
    "run_phase2_validation",
    "run_validation",
    "startup_edge_validation",
]
