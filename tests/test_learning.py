"""Tests for legacy CEO learning engine."""

import memory.memory_manager as mm
from core.ceo import CEO


def test_ceo_learning_cycle(tmp_path, monkeypatch):
    sandbox_mem = tmp_path / "long_term_memory.json"
    monkeypatch.setattr(mm, "MEMORY_FILE", str(sandbox_mem))

    ceo = CEO()
    result = ceo.simulate_decision("Build AI Study Assistant")
    best = result["best_choice"]
    actual = best["outcome"]

    ceo.learning_engine.record_outcome(
        result["goal"],
        best["option"],
        best["outcome"],
        actual,
    )
    stats = ceo.learning_engine.update_learning()
    assert stats is not None