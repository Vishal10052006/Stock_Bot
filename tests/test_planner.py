"""Tests for legacy CEO strategy planning."""

import memory.memory_manager as mm
from core.ceo import CEO


def test_ceo_plan_strategies(tmp_path, monkeypatch):
    sandbox_mem = tmp_path / "long_term_memory.json"
    monkeypatch.setattr(mm, "MEMORY_FILE", str(sandbox_mem))

    ceo = CEO()
    ceo.add_goal("Build AI Study Assistant")
    strategies = ceo.plan_strategies()
    assert isinstance(strategies, list)
    assert len(strategies) > 0