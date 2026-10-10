#!/usr/bin/env python3
"""CLI wrapper for the final Monitoring Engine empirical completion gate."""

import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from monitoring.empirical_completion import main

if __name__ == "__main__":
    raise SystemExit(main())
