"""Edge Gate continuous validation package."""

from .calendar_check import CalendarIntegrityReport, check_market_data_integrity
from .fingerprint import compute_validation_fingerprint, dataset_content_hash
from .gate import EdgeGate
from .models import EdgeState, EdgeStatus, GateRules, ValidationRun
from .runner import run_validation
from .startup import StartupHookResult, is_market_hours_ist, startup_edge_validation
from .store import CorruptedStoreError, EdgeValidationStore

__all__ = [
    "CalendarIntegrityReport",
    "CorruptedStoreError",
    "EdgeGate",
    "EdgeState",
    "EdgeStatus",
    "EdgeValidationStore",
    "GateRules",
    "StartupHookResult",
    "ValidationRun",
    "check_market_data_integrity",
    "compute_validation_fingerprint",
    "dataset_content_hash",
    "is_market_hours_ist",
    "run_validation",
    "startup_edge_validation",
]
