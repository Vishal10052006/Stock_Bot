"""Thin adapter around the authoritative experiments.registry contracts.

Provides full backward compatibility with legacy callers while exposing
the complete C03 Experiment Registry capabilities.
"""

from __future__ import annotations

from experiments.registry import (
    DEFAULT_EXPERIMENT_REGISTRY_PATH,
    ExperimentArtifact,
    ExperimentRegistry,
    ExperimentStatus,
    LineageVerificationReport,
    RegisteredExperiment,
)

__all__ = [
    "DEFAULT_EXPERIMENT_REGISTRY_PATH",
    "ExperimentArtifact",
    "ExperimentRegistry",
    "ExperimentStatus",
    "LineageVerificationReport",
    "RegisteredExperiment",
]
