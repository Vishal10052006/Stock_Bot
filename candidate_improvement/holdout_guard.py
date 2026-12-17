"""Holdout sealing and access control guard for STOCK_BOT research partitions.

Enforces strict governance preventing strategy optimization or parameter tuning workflows
from consuming sealed out-of-sample holdout partitions (specifically P4: 2026-09-16 to 2026-10-24).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from enum import Enum
from typing import Any


class HoldoutViolationError(RuntimeError):
    """Raised when an unauthorized workflow attempts to evaluate or optimize on sealed holdout data."""


class ResearchWorkflowMode(str, Enum):
    """Permitted research workflow execution modes."""

    DISCOVERY = "DISCOVERY"
    PARAMETER_TUNING = "PARAMETER_TUNING"
    OPTIMIZATION = "OPTIMIZATION"
    RESEARCH_EXPLORATION = "RESEARCH_EXPLORATION"
    INTERMEDIATE_VALIDATION = "INTERMEDIATE_VALIDATION"
    FINAL_SEALED_HOLDOUT_EVALUATION = "FINAL_SEALED_HOLDOUT_EVALUATION"


@dataclass(frozen=True, slots=True)
class PartitionBoundary:
    """Formal partition boundary contract."""

    partition_id: str
    start_date: date
    end_date: date
    description: str
    sealed: bool
    label: str


SEALED_HOLDOUT_PARTITION_ID = "P4_FINAL_OUT_OF_SAMPLE_HOLDOUT"
SEALED_HOLDOUT_START = date(2026, 9, 16)
SEALED_HOLDOUT_END = date(2026, 10, 24)

REGISTERED_PARTITIONS: tuple[PartitionBoundary, ...] = (
    PartitionBoundary(
        partition_id="P1_IN_SAMPLE_DISCOVERY",
        start_date=date(2025, 10, 24),
        end_date=date(2026, 5, 31),
        description="In-sample historical discovery and bounds calibration.",
        sealed=False,
        label="IN_SAMPLE",
    ),
    PartitionBoundary(
        partition_id="P2_WALK_FORWARD_INTERMEDIATE",
        start_date=date(2026, 6, 1),
        end_date=date(2026, 8, 2),
        description="Out-of-sample intermediate walk-forward validation.",
        sealed=False,
        label="OUT_OF_SAMPLE_INTERMEDIATE",
    ),
    PartitionBoundary(
        partition_id="P3_PREVIOUSLY_OBSERVED_BEAR",
        start_date=date(2026, 8, 3),
        end_date=date(2026, 9, 15),
        description="Previously observed August-September 2026 macro bear market.",
        sealed=False,
        label="PREVIOUSLY_OBSERVED",
    ),
    PartitionBoundary(
        partition_id=SEALED_HOLDOUT_PARTITION_ID,
        start_date=SEALED_HOLDOUT_START,
        end_date=SEALED_HOLDOUT_END,
        description="Sealed pristine blind holdout partition.",
        sealed=True,
        label="SEALED_PRISTINE_HOLDOUT",
    ),
)


class HoldoutGuard:
    """Governance guard preventing leakage or premature inspection of sealed holdout data."""

    @staticmethod
    def _to_date(dt: date | datetime) -> date:
        if isinstance(dt, datetime):
            return dt.date()
        return dt

    @classmethod
    def check_access(
        cls,
        start: date | datetime,
        end: date | datetime,
        workflow_mode: ResearchWorkflowMode | str,
    ) -> None:
        """
        Validate whether the requested date range may be evaluated under the workflow mode.

        Raises:
            HoldoutViolationError: If evaluation intersects P4 during tuning/discovery.
        """
        req_start = cls._to_date(start)
        req_end = cls._to_date(end)

        if isinstance(workflow_mode, str):
            try:
                mode = ResearchWorkflowMode(workflow_mode.upper())
            except ValueError:
                mode = ResearchWorkflowMode.RESEARCH_EXPLORATION
        else:
            mode = workflow_mode

        # Check intersection with sealed holdout P4
        intersects_holdout = not (
            req_end < SEALED_HOLDOUT_START or req_start > SEALED_HOLDOUT_END
        )

        if intersects_holdout:
            forbidden_modes = {
                ResearchWorkflowMode.DISCOVERY,
                ResearchWorkflowMode.PARAMETER_TUNING,
                ResearchWorkflowMode.OPTIMIZATION,
                ResearchWorkflowMode.RESEARCH_EXPLORATION,
                ResearchWorkflowMode.INTERMEDIATE_VALIDATION,
            }
            if mode in forbidden_modes:
                raise HoldoutViolationError(
                    f"Access to sealed holdout partition '{SEALED_HOLDOUT_PARTITION_ID}' "
                    f"({SEALED_HOLDOUT_START} to {SEALED_HOLDOUT_END}) is strictly prohibited "
                    f"during workflow mode '{mode.value}'. Holdout evaluation requires "
                    f"explicit '{ResearchWorkflowMode.FINAL_SEALED_HOLDOUT_EVALUATION.value}' mode."
                )

    @classmethod
    def get_holdout_seal_metadata(cls) -> dict[str, Any]:
        """Return deterministic metadata describing the sealed holdout and registered partitions."""
        return {
            "sealed_partition_id": SEALED_HOLDOUT_PARTITION_ID,
            "sealed_range": {
                "start_date": SEALED_HOLDOUT_START.isoformat(),
                "end_date": SEALED_HOLDOUT_END.isoformat(),
            },
            "status": "SEALED_PRISTINE",
            "enforcement_active": True,
            "registered_partitions": [
                {
                    "partition_id": p.partition_id,
                    "start_date": p.start_date.isoformat(),
                    "end_date": p.end_date.isoformat(),
                    "label": p.label,
                    "sealed": p.sealed,
                    "description": p.description,
                }
                for p in REGISTERED_PARTITIONS
            ],
        }

