"""Phase 1 pytest fixtures guaranteeing environment isolation across tests."""

from __future__ import annotations

import os
from typing import Iterator

import pytest


@pytest.fixture(autouse=True)
def _restore_os_environ() -> Iterator[None]:
    """Snapshot and restore os.environ so Phase 1 tests never leak env state."""
    snapshot = os.environ.copy()
    try:
        yield
    finally:
        os.environ.clear()
        os.environ.update(snapshot)
