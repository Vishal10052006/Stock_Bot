"""Tests for legacy CEO async execution."""

import asyncio
import memory.memory_manager as mm
from core.ceo import CEO


def test_ceo_act(tmp_path, monkeypatch):
    sandbox_mem = tmp_path / "long_term_memory.json"
    monkeypatch.setattr(mm, "MEMORY_FILE", str(sandbox_mem))

    ceo = CEO()
    asyncio.run(ceo.act("Write a blog about AI"))