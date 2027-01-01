"""Unit and regression tests for publisher instance lock with stale PID and kernel flock detection."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

import scripts.publish_live_review_snapshot as pub


def test_publisher_lock_lifecycle(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Test standard acquire and release of publisher lock."""
    test_lock = tmp_path / ".publisher_test.lock"
    monkeypatch.setattr(pub, "PUBLISHER_LOCK_FILE", test_lock)
    monkeypatch.setattr(pub, "_PUBLISHER_LOCK_FD", None)

    try:
        fd = pub.acquire_publisher_lock()
        assert fd is not None
        assert test_lock.exists()

        content = json.loads(test_lock.read_text())
        assert content["pid"] == os.getpid()

        # Idempotent re-acquisition in same process
        fd2 = pub.acquire_publisher_lock()
        assert fd2 == fd
    finally:
        pub.release_publisher_lock()

    assert not test_lock.exists() or pub._PUBLISHER_LOCK_FD is None


def test_publisher_lock_stale_pid_reclamation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Test that a stale lock with dead PID or foreign PID is cleanly reclaimed without PermissionError."""
    test_lock = tmp_path / ".publisher_stale_test.lock"
    test_lock.write_text(json.dumps({
        "pid": 35,  # Simulates stale low PID that caused PermissionError on Linux
        "started_at": "2026-11-18T09:30:16.874249+00:00",
        "version": "1.0",
        "command": ["scripts/publish_live_review_snapshot.py"],
    }))

    monkeypatch.setattr(pub, "PUBLISHER_LOCK_FILE", test_lock)
    monkeypatch.setattr(pub, "_PUBLISHER_LOCK_FD", None)

    try:
        # Must not raise PermissionError or RuntimeError
        fd = pub.acquire_publisher_lock()
        assert fd is not None

        content = json.loads(test_lock.read_text())
        assert content["pid"] == os.getpid()
    finally:
        pub.release_publisher_lock()


def test_publisher_lock_concurrent_exclusion(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Test that two separate processes cannot hold publisher lock simultaneously."""
    test_lock = tmp_path / ".publisher_concurrency.lock"
    monkeypatch.setattr(pub, "PUBLISHER_LOCK_FILE", test_lock)
    monkeypatch.setattr(pub, "_PUBLISHER_LOCK_FD", None)

    try:
        fd = pub.acquire_publisher_lock()
        assert fd is not None

        # Try acquiring in a subprocess
        cmd = [
            sys.executable,
            "-c",
            f"import scripts.publish_live_review_snapshot as pub; "
            f"pub.PUBLISHER_LOCK_FILE = pub.Path('{test_lock}'); "
            f"pub.acquire_publisher_lock()",
        ]
        res = subprocess.run(cmd, capture_output=True, text=True)
        assert res.returncode != 0
        assert "Multiple publishers are strictly forbidden" in res.stderr
    finally:
        pub.release_publisher_lock()
