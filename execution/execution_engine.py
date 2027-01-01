"""DEPRECATED worker-stub for analysis worker orchestration (NOT broker execution).

.. deprecated:: Phase 6
    This module is intentionally NOT the broker execution layer.
    Financial order execution belongs exclusively to :class:`execution.engine.ExecutionEngine`
    (the authoritative 7-state OMS) and must require a validated risk-approved trading decision;
    no broker orders are ever placed here.
"""

from __future__ import annotations

from typing import Any
import warnings

from workers.worker_loader import WorkerLoader
from workers.worker_registry import WorkerRegistry


class ExecutionEngine:
    """DEPRECATED analysis worker adapter (NOT the OMS or broker executor).

    This legacy-compatible adapter does not:
        - plan generic commands
        - route tasks
        - score outputs with a critic
        - manufacture trading confidence
        - generate trading decisions
        - perform reinforcement learning
        - place broker orders
    """

    def __init__(self) -> None:
        warnings.warn(
            "execution.execution_engine.ExecutionEngine is deprecated; use execution.engine.ExecutionEngine for OMS execution.",
            DeprecationWarning,
            stacklevel=2,
        )
        self.registry = WorkerRegistry()
        WorkerLoader(self.registry).load_workers()

    async def run(
        self,
        command: Any,
        worker_name: str,
    ) -> list[dict[str, Any]]:
        """Execute exactly one registered worker.

        No planning, critic scoring, reinforcement learning, or
        financial order execution occurs here.
        """
        result = self.execute(command, worker_name)
        return [result]

    def execute(
        self,
        task: Any,
        worker_name: str,
    ) -> dict[str, Any]:
        """Invoke one registered worker and return its result."""
        worker = self.registry.get_worker(worker_name)

        result = worker.execute(task)

        if not isinstance(result, dict):
            raise TypeError(
                f"Worker '{worker_name}' must return a dict, "
                f"got {type(result).__name__}"
            )

        return result
