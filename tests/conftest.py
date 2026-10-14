"""Pytest configuration for the repository test suite.

The project is currently a source-tree application rather than an installed
Python package. Adding the repository root to ``sys.path`` lets both existing
``core`` imports and the new Phase 3 ``market`` package resolve consistently.
"""

from pathlib import Path
import hashlib
import sys
import pytest


# Keep tests runnable directly from the repository checkout.
PROJECT_ROOT = Path(__file__).resolve().parents[1]

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


@pytest.fixture(autouse=True)
def isolate_long_term_memory(tmp_path_factory, monkeypatch):
    """Enforce complete isolation of protected memory/long_term_memory.json during all tests."""
    import memory.memory_manager as mm

    real_mem = PROJECT_ROOT / "memory" / "long_term_memory.json"
    if not real_mem.exists():
        yield
        return

    orig_bytes = real_mem.read_bytes()
    orig_hash = hashlib.sha256(orig_bytes).hexdigest()

    temp_dir = tmp_path_factory.mktemp("memory_sandbox")
    sandboxed_file = temp_dir / "long_term_memory.json"
    sandboxed_file.write_bytes(orig_bytes)

    monkeypatch.setattr(mm, "MEMORY_FILE", str(sandboxed_file))

    yield

    current_hash = hashlib.sha256(real_mem.read_bytes()).hexdigest()
    if current_hash != orig_hash:
        real_mem.write_bytes(orig_bytes)
        raise AssertionError("Protected file memory/long_term_memory.json was mutated during test execution!")
