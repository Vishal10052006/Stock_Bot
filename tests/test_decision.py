"""Tests for legacy CEO decision simulation."""

import memory.memory_manager as mm
from core.ceo import CEO


def test_ceo_simulate_decision(tmp_path, monkeypatch):
    sandbox_mem = tmp_path / "long_term_memory.json"
    monkeypatch.setattr(mm, "MEMORY_FILE", str(sandbox_mem))

    ceo = CEO()
    result = ceo.simulate_decision("Build AI Study Assistant")
    assert result is not None
    assert "best_choice" in result
    assert "options" in result
